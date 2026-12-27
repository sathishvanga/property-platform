import { fireEvent, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { AppRoutes } from "@/routes";
import {
  agreementFileFixture,
  agreementFixture,
  agreementSignerFixture,
  meFixture,
  MEMBERS,
  tenancyFixture,
  type Role,
  type Schemas,
} from "@/test/fixtures";
import { renderWithProviders } from "@/test/render";
import { server } from "@/test/server";
import { s3Upload } from "../listings/upload";

type Agreement = Schemas["AgreementOut"];

function signIn(role: Role) {
  server.use(
    http.get("*/api/v1/auth/me", () => HttpResponse.json(meFixture(role))),
    http.get("*/api/v1/members", () => HttpResponse.json({ items: MEMBERS, next_cursor: null })),
  );
}

function onTenancy(agreement: Agreement, tenancy: Partial<Schemas["TenancyOut"]> = {}) {
  const state = { a: agreement };
  server.use(
    http.get("*/api/v1/tenancies/t-riverside", () =>
      HttpResponse.json(tenancyFixture({ status: "draft", agreement_status: state.a.status, ...tenancy })),
    ),
    http.get("*/api/v1/tenancies/t-riverside/agreement", () => HttpResponse.json(state.a)),
  );
  return state;
}

const pdf = () => new File(["%PDF-1.7"], "AST 2027.pdf", { type: "application/pdf" });

test("staff upload the agreement with its details and the responsibility confirmation", async () => {
  signIn("agency_staff");
  const state = onTenancy(agreementFixture({ can_upload_unsigned: true, can_cancel: true }));
  const post = vi.spyOn(s3Upload, "post").mockImplementation(async (_u, _f, onProgress) => onProgress(100));
  let confirmBody: Record<string, unknown> = {};
  server.use(
    http.post("*/api/v1/agreements/ag-1/files/presign", async ({ request }) => {
      expect(await request.json()).toEqual({ kind: "unsigned", signer_id: null });
      return HttpResponse.json({ upload_id: "up-1", upload: { url: "https://documents.test/", fields: { key: "incoming/x" } }, max_bytes: 20971520 });
    }),
    http.post("*/api/v1/agreements/ag-1/files", async ({ request }) => {
      confirmBody = (await request.json()) as Record<string, unknown>;
      state.a = agreementFixture({ status: "agency_draft_uploaded", title: "Assured shorthold tenancy", files: [agreementFileFixture()], can_release: true });
      return HttpResponse.json(state.a, { status: 201 });
    }),
  );
  renderWithProviders(<AppRoutes />, { route: "/tenancies/t-riverside?section=documents" });
  await screen.findByRole("region", { name: "Agreement" });
  await userEvent.click(within(screen.getByRole("navigation", { name: "Tenancy sections" })).getByRole("link", { name: "Overview" }));
  expect(await screen.findByText("The tenancy agreement must be completed before the tenancy can start.")).toBeInTheDocument();
  expect(screen.getByRole("button", { name: "Activate tenancy" })).toBeDisabled();
  await userEvent.click(within(screen.getByRole("navigation", { name: "Tenancy sections" })).getByRole("link", { name: "Agreement" }));
  const card = await screen.findByRole("region", { name: "Agreement" });
  expect(await within(card).findByText("Awaiting agency upload")).toBeInTheDocument();

  await userEvent.click(within(card).getByRole("button", { name: "Upload agreement" }));
  const dialog = screen.getByRole("dialog", { name: "Upload the agreement" });
  await userEvent.click(within(dialog).getByRole("button", { name: "Upload" }));
  expect(within(dialog).getByText("Choose a file")).toBeInTheDocument();
  expect(within(dialog).getByText("Enter a title")).toBeInTheDocument();
  expect(within(dialog).getByText("Confirm that you are responsible for choosing a suitable agreement")).toBeInTheDocument();

  fireEvent.change(within(dialog).getByLabelText("File"), { target: { files: [new File(["x"], "notes.txt")] } });
  await userEvent.type(within(dialog).getByLabelText("Title"), "Assured shorthold tenancy");
  await userEvent.click(within(dialog).getByRole("button", { name: "Upload" }));
  expect(within(dialog).getByText("Upload the agreement as a PDF or Word (DOCX) file")).toBeInTheDocument();
  expect(post).not.toHaveBeenCalled();

  fireEvent.change(within(dialog).getByLabelText("File"), { target: { files: [pdf()] } });
  await userEvent.type(within(dialog).getByLabelText("Version label (optional)"), "v1");
  fireEvent.change(within(dialog).getByLabelText("Sign by (optional)"), { target: { value: "2027-02-01" } });
  await userEvent.click(within(dialog).getByLabelText("I confirm we are responsible for choosing a suitable agreement for this tenancy"));
  await userEvent.click(within(dialog).getByRole("button", { name: "Upload" }));
  expect(await screen.findByRole("status")).toHaveTextContent("Agreement uploaded");
  expect(post.mock.calls[0][3]).toEqual({ sendContentType: false });
  expect(confirmBody).toEqual({
    kind: "unsigned",
    title: "Assured shorthold tenancy",
    document_type: "tenancy_agreement",
    jurisdiction: "england",
    version_label: "v1",
    signing_deadline: "2027-02-01",
    responsibility_confirmed: true,
    upload_id: "up-1",
    filename: "AST 2027.pdf",
  });
  expect(await within(card).findByText("Agency draft uploaded")).toBeInTheDocument();
  expect(within(card).getByRole("listitem", { name: "Agreement 1" })).toHaveTextContent("AST 2027.pdf");
  post.mockRestore();
});

test("releasing with a landlord and another party", async () => {
  signIn("agency_staff");
  onTenancy(
    agreementFixture({
      status: "agency_draft_uploaded",
      files: [agreementFileFixture()],
      can_release: true,
      can_upload_unsigned: true,
      landlord_choices: [{ user_id: "u-james", name: "James Anderson" }],
    }),
  );
  let body: unknown = null;
  server.use(
    http.post("*/api/v1/agreements/ag-1/release", async ({ request }) => {
      body = await request.json();
      return HttpResponse.json(agreementFixture({ status: "awaiting_tenant_signature", signers: [agreementSignerFixture()] }));
    }),
  );
  renderWithProviders(<AppRoutes />, { route: "/tenancies/t-riverside?section=documents" });
  await userEvent.click(await screen.findByRole("button", { name: "Send for signature" }));
  const dialog = screen.getByRole("dialog", { name: "Send for signature" });
  await userEvent.click(within(dialog).getByLabelText("James Anderson"));
  await userEvent.type(within(dialog).getByLabelText("Other party who must sign (optional)"), "Gail Guarantor");
  await userEvent.click(within(dialog).getByRole("button", { name: "Add party" }));
  await userEvent.click(within(dialog).getByRole("button", { name: "Send to tenants" }));
  expect(await screen.findByRole("status")).toHaveTextContent("Agreement sent for signature");
  expect(body).toEqual({ landlord_user_ids: ["u-james"], other_parties: ["Gail Guarantor"] });
});

test("reviewing: accept one copy, ask another signer for a correction, then complete", async () => {
  signIn("agency_staff");
  const sarahCopy = agreementFileFixture({ id: "f-s1", kind: "signed", signer_id: "s-sarah", is_current: false, display_filename: "signed.pdf" });
  const tomCopy = agreementFileFixture({ id: "f-t1", kind: "signed", version_no: 2, signer_id: "s-tom", is_current: false, display_filename: "tom.jpg", on_behalf: true, on_behalf_reason: "Signed at the office" });
  onTenancy(
    agreementFixture({
      status: "under_agency_review",
      files: [agreementFileFixture({ is_current: true }), sarahCopy, tomCopy],
      signers: [
        agreementSignerFixture({ status: "received", current_file_id: "f-s1", can_accept: true, can_request_correction: true }),
        agreementSignerFixture({ id: "s-tom", name: "Tom Reid", has_account: false, status: "received", current_file_id: "f-t1", can_accept: true, can_request_correction: true }),
      ],
      can_cancel: true,
    }),
  );
  const calls: string[] = [];
  let reason: unknown = null;
  server.use(
    http.post("*/api/v1/agreements/ag-1/signers/:id/accept", ({ params }) => {
      calls.push(`accept ${String(params.id)}`);
      return HttpResponse.json(agreementFixture({ status: "under_agency_review" }));
    }),
    http.post("*/api/v1/agreements/ag-1/signers/:id/correction", async ({ params, request }) => {
      calls.push(`correction ${String(params.id)}`);
      reason = await request.json();
      return HttpResponse.json(agreementFixture({ status: "correction_requested" }));
    }),
  );
  renderWithProviders(<AppRoutes />, { route: "/tenancies/t-riverside?section=documents" });
  const sarah = await screen.findByRole("listitem", { name: "Sarah Williams" });
  expect(screen.getByRole("listitem", { name: "Signed copy 2" })).toHaveTextContent("Tom Reid · by Emma Carter");
  expect(screen.getByRole("listitem", { name: "Signed copy 2" })).toHaveTextContent("on their behalf: Signed at the office");
  await userEvent.click(within(sarah).getByRole("button", { name: "Accept" }));
  expect(await screen.findByRole("status")).toHaveTextContent("Signed copy accepted");
  const tom = screen.getByRole("listitem", { name: "Tom Reid" });
  expect(within(tom).getByText("Tenant · no account yet")).toBeInTheDocument();
  await userEvent.click(within(tom).getByRole("button", { name: "Ask for a correction" }));
  const dialog = screen.getByRole("dialog", { name: "Ask Tom Reid for a correction" });
  await userEvent.click(within(dialog).getByRole("button", { name: "Ask for a correction" }));
  expect(within(dialog).getByText("Enter a reason")).toBeInTheDocument();
  await userEvent.type(within(dialog).getByLabelText("Reason"), "Page 3 is not signed");
  await userEvent.click(within(dialog).getByRole("button", { name: "Ask for a correction" }));
  await vi.waitFor(() => expect(calls).toEqual(["accept s-sarah", "correction s-tom"]));
  expect(reason).toEqual({ reason: "Page 3 is not signed" });
});

test("completing with an accepted signed copy", async () => {
  signIn("agency_staff");
  const copy = agreementFileFixture({ id: "f-s1", kind: "signed", version_no: 1, signer_id: "s-sarah", is_current: false, display_filename: "signed.pdf" });
  onTenancy(
    agreementFixture({
      status: "under_agency_review",
      files: [agreementFileFixture(), copy],
      signers: [agreementSignerFixture({ status: "accepted", current_file_id: "f-s1" })],
      can_complete: true,
    }),
  );
  let body: unknown = null;
  server.use(
    http.post("*/api/v1/agreements/ag-1/complete", async ({ request }) => {
      body = await request.json();
      return HttpResponse.json(agreementFixture({ status: "completed", executed_file_id: "f-s1" }));
    }),
  );
  renderWithProviders(<AppRoutes />, { route: "/tenancies/t-riverside?section=documents" });
  expect(await screen.findByRole("button", { name: "Upload executed copy" })).toBeInTheDocument();
  await userEvent.click(screen.getByRole("button", { name: "Mark completed" }));
  const dialog = screen.getByRole("dialog", { name: "Mark the agreement completed" });
  expect(within(dialog).getByLabelText("Executed copy")).toHaveValue("f-s1");
  await userEvent.click(within(dialog).getByRole("button", { name: "Mark completed" }));
  expect(await screen.findByRole("status")).toHaveTextContent("Agreement completed");
  expect(body).toEqual({ executed_file_id: "f-s1" });
});

test("a landlord approves when their approval is required", async () => {
  signIn("landlord");
  onTenancy(
    agreementFixture({
      status: "agency_draft_uploaded",
      landlord_approval_required: true,
      waiting_for_landlord: true,
      files: [agreementFileFixture()],
      can_approve: true,
    }),
    { can_manage: false },
  );
  let approved = false;
  server.use(
    http.post("*/api/v1/agreements/ag-1/approve", () => {
      approved = true;
      return HttpResponse.json(agreementFixture({ status: "agency_draft_uploaded", landlord_approval_required: true }));
    }),
  );
  renderWithProviders(<AppRoutes />, { route: "/tenancies/t-riverside?section=documents" });
  const card = await screen.findByRole("region", { name: "Agreement" });
  expect(await within(card).findByText("Waiting for landlord approval")).toBeInTheDocument();
  expect(within(card).getByRole("button", { name: "Download Agreement 1" })).toBeInTheDocument();
  expect(within(card).queryByRole("button", { name: "Send for signature" })).toBeNull();
  await userEvent.click(within(card).getByRole("button", { name: "Approve agreement" }));
  expect(await screen.findByRole("status")).toHaveTextContent("Agreement approved");
  expect(approved).toBe(true);
});

test("a rejected file says so instead of waiting for the landlord", async () => {
  signIn("agency_staff");
  onTenancy(
    agreementFixture({
      status: "agency_draft_uploaded",
      landlord_approval_required: true,
      waiting_for_landlord: true,
      file_rejected: true,
      files: [agreementFileFixture({ scan_status: "infected", can_download: false })],
      can_upload_unsigned: true,
    }),
  );
  renderWithProviders(<AppRoutes />, { route: "/tenancies/t-riverside?section=documents" });
  const card = await screen.findByRole("region", { name: "Agreement" });
  expect(await within(card).findByText("File rejected")).toBeInTheDocument();
  expect(within(card).getByText("The security check rejected this file. Upload a new version of the agreement.")).toBeInTheDocument();
  expect(within(card).queryByText("Waiting for landlord approval")).toBeNull();
});
