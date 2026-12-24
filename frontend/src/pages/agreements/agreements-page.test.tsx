import { fireEvent, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { AppRoutes } from "@/routes";
import { agreementFileFixture, agreementFixture, agreementListItem, agreementSignerFixture, meFixture, type Role } from "@/test/fixtures";
import { renderWithProviders } from "@/test/render";
import { server } from "@/test/server";
import { s3Upload } from "../listings/upload";

function signIn(role: Role) {
  server.use(http.get("*/api/v1/auth/me", () => HttpResponse.json(meFixture(role))));
}

const RIVERSIDE = { tenancy_id: "t-riverside", property_id: "p-riverside", property_address: "24 Riverside Apartments, London E14 2AB" };

test("a tenant reads what to do, downloads and uploads their signed copy", async () => {
  signIn("applicant");
  const state = {
    a: agreementFixture({
      status: "awaiting_tenant_signature",
      title: "Assured shorthold tenancy",
      signing_deadline: "2027-02-01",
      files: [agreementFileFixture()],
      signers: [agreementSignerFixture({ is_me: true, can_upload: true })],
    }),
  };
  const post = vi.spyOn(s3Upload, "post").mockResolvedValue(undefined);
  const assign = vi.fn();
  vi.stubGlobal("location", { ...window.location, assign });
  let confirm: Record<string, unknown> = {};
  server.use(
    http.get("*/api/v1/agreements", () =>
      HttpResponse.json({ items: [agreementListItem({ ...RIVERSIDE, status: state.a.status, title: "Assured shorthold tenancy", action_needed: true })], next_cursor: null }),
    ),
    http.get("*/api/v1/tenancies/t-riverside/agreement", () => HttpResponse.json(state.a)),
    http.get("*/api/v1/agreements/ag-1/files/f-v1/download", () => HttpResponse.json({ url: "https://documents.test/get/f-v1", expires_in: 300 })),
    http.post("*/api/v1/agreements/ag-1/files/presign", () =>
      HttpResponse.json({ upload_id: "up-2", upload: { url: "https://documents.test/", fields: { key: "incoming/y" } }, max_bytes: 20971520 }),
    ),
    http.post("*/api/v1/agreements/ag-1/files", async ({ request }) => {
      confirm = (await request.json()) as Record<string, unknown>;
      state.a = agreementFixture({
        status: "signed_document_received",
        files: [agreementFileFixture(), agreementFileFixture({ id: "f-s1", kind: "signed", signer_id: "s-sarah", display_filename: "signed.pdf", is_current: false })],
        signers: [agreementSignerFixture({ is_me: true, status: "received", can_upload: true })],
      });
      return HttpResponse.json(state.a, { status: 201 });
    }),
  );
  renderWithProviders(<AppRoutes />, { route: "/agreements" });
  const section = await screen.findByRole("region", { name: "24 Riverside Apartments, London E14 2AB" });
  expect(await within(section).findByText("Ready to sign")).toBeInTheDocument();
  expect(within(section).getByText("Download the agreement, sign it the way the agent or landlord asked, then upload your signed copy.")).toBeInTheDocument();
  expect(within(section).getByText("Please sign by 01 Feb 2027.")).toBeInTheDocument();
  await userEvent.click(within(section).getByRole("button", { name: "Download the agreement" }));
  await vi.waitFor(() => expect(assign).toHaveBeenCalledWith("https://documents.test/get/f-v1"));

  await userEvent.click(within(section).getByRole("button", { name: "Upload signed copy" }));
  const dialog = screen.getByRole("dialog", { name: "Upload your signed copy" });
  expect(within(dialog).getByText(/not the same as the agreement being complete/)).toBeInTheDocument();
  fireEvent.change(within(dialog).getByLabelText("File"), { target: { files: [new File(["\xff\xd8"], "scan.jpg", { type: "image/jpeg" })] } });
  await userEvent.click(within(dialog).getByRole("button", { name: "Upload" }));
  expect(await screen.findByRole("status")).toHaveTextContent("Signed copy uploaded");
  expect(confirm).toEqual({ kind: "signed", signer_id: "s-sarah", on_behalf_reason: null, responsibility_confirmed: false, upload_id: "up-2", filename: "scan.jpg" });
  expect(await within(section).findByText("We've received your signed copy. It is checked before the agreement is complete.")).toBeInTheDocument();
  expect(within(section).getByText(/Received .*: signed.pdf/)).toBeInTheDocument();
  post.mockRestore();
  vi.unstubAllGlobals();
});

test("a correction is explained to the tenant", async () => {
  signIn("tenant");
  server.use(
    http.get("*/api/v1/agreements", () =>
      HttpResponse.json({ items: [agreementListItem({ ...RIVERSIDE, status: "correction_requested", action_needed: true })], next_cursor: null }),
    ),
    http.get("*/api/v1/tenancies/t-riverside/agreement", () =>
      HttpResponse.json(
        agreementFixture({
          status: "correction_requested",
          files: [agreementFileFixture()],
          signers: [agreementSignerFixture({ is_me: true, status: "correction_requested", correction_reason: "Page 3 is not signed", can_upload: true })],
        }),
      ),
    ),
  );
  renderWithProviders(<AppRoutes />, { route: "/agreements" });
  expect(await screen.findByText("Your signed copy needs a correction: Page 3 is not signed")).toBeInTheDocument();
  expect(screen.getByText("Correction needed")).toBeInTheDocument();
});

test("the agency list shows counts, statuses and what needs action", async () => {
  signIn("agency_admin");
  server.use(
    http.get("*/api/v1/agreements/summary", () =>
      HttpResponse.json({ awaiting_upload: 2, awaiting_approval: 1, ready_to_release: 0, awaiting_signature: 3, ready_for_review: 1, under_review: 0, awaiting_other_signature: 0 }),
    ),
    http.get("*/api/v1/agreements", ({ request }) => {
      const status = new URL(request.url).searchParams.get("status");
      const items = [
        agreementListItem({ ...RIVERSIDE, status: "signed_document_received", title: "AST", signing_deadline: "2027-02-01", action_needed: true }),
        agreementListItem({ id: "ag-2", tenancy_id: "t-alder", property_id: "p-alder", property_address: "15 Alder Court, London E14 9XY", status: "agency_draft_uploaded", title: "AST", waiting_for_landlord: true }),
      ];
      return HttpResponse.json({ items: status ? items.filter((i) => i.status === status) : items, next_cursor: null });
    }),
  );
  renderWithProviders(<AppRoutes />, { route: "/agreements" });
  expect(await screen.findByRole("heading", { level: 1, name: "Agreements" })).toBeInTheDocument();
  const counts = await screen.findByRole("region", { name: "Agreements" });
  expect(within(counts).getByText("Awaiting tenant signature").nextSibling).toHaveTextContent("3");
  const first = await screen.findByRole("link", { name: /24 Riverside Apartments/ });
  expect(first).toHaveAttribute("href", "/tenancies/t-riverside");
  expect(within(first).getByText("Signed document received")).toBeInTheDocument();
  expect(within(first).getByText("Action needed")).toBeInTheDocument();
  const second = screen.getByRole("link", { name: /15 Alder Court/ });
  expect(within(second).getByText("Waiting for landlord approval")).toBeInTheDocument();
  await userEvent.selectOptions(screen.getByLabelText("Show"), "agency_draft_uploaded");
  await vi.waitFor(() => expect(screen.queryByRole("link", { name: /24 Riverside Apartments/ })).toBeNull());
});

test("home shows the action-needed card", async () => {
  signIn("landlord");
  server.use(
    http.get("*/api/v1/agreements", () =>
      HttpResponse.json({
        items: [agreementListItem({ id: "ag-2", tenancy_id: "t-alder", property_id: "p-alder", property_address: "15 Alder Court, London E14 9XY", status: "agency_draft_uploaded", title: "AST", waiting_for_landlord: true, action_needed: true })],
        next_cursor: null,
      }),
    ),
  );
  renderWithProviders(<AppRoutes />, { route: "/home" });
  const card = await screen.findByRole("region", { name: "Action needed" });
  const row = within(card).getByRole("link", { name: /15 Alder Court/ });
  expect(row).toHaveAttribute("href", "/tenancies/t-alder");
  expect(within(row).getByText("Approve the agreement")).toBeInTheDocument();
});

test("Your uploads lists the tenant's own copies only", async () => {
  signIn("tenant");
  server.use(
    http.get("*/api/v1/agreements", () => HttpResponse.json({ items: [agreementListItem({ ...RIVERSIDE, status: "completed", title: "Assured shorthold tenancy" })], next_cursor: null })),
    http.get("*/api/v1/tenancies/t-riverside/agreement", () =>
      HttpResponse.json(
        agreementFixture({
          status: "signed_document_received",
          files: [
            agreementFileFixture(),
            agreementFileFixture({ id: "f-mine", kind: "signed", signer_id: "s-sarah", display_filename: "mine.pdf", is_current: false }),
            agreementFileFixture({ id: "f-theirs", kind: "signed", signer_id: "s-other", display_filename: "landlord-copy.pdf", is_current: false }),
          ],
          signers: [agreementSignerFixture({ is_me: true, status: "received" })],
        }),
      ),
    ),
  );
  renderWithProviders(<AppRoutes />, { route: "/agreements" });
  expect(await screen.findByText(/Received .*: mine.pdf/)).toBeInTheDocument();
  expect(screen.queryByText(/landlord-copy.pdf/)).toBeNull();
});
