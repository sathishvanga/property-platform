# Agreements (Sub-project 4) Part 03: Frontend

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking. Read `2026-12-16-agreements-00-overview.md` first: its Global Constraints, owner decisions, plan-writer notes and shared contracts apply to every task here.

**Spec:** `docs/superpowers/specs/2026-12-13-agreements-design.md` (binding).

### Task F-1: Agreement card on the tenancy page

Spec section 10, first rows. The tenancy detail (agency, owner and landlords) shows the agreement card: status with the blueprint label (or "Waiting for landlord approval"), steps, signers with per-signer status, the actions of the current step, versions and copies with downloads and scan state, and the event history. Dialogs: upload (file, title, type, jurisdiction, version label, deadline, responsibility confirmation, progress), signed copy (own or on behalf with a reason), executed copy, release (landlords and other parties), reason (correction or cancel) and complete. Activation is disabled until the agreement is completed, with the reason; a draft whose agreement has uploads is cancelled, not deleted. The S3 POST helper can leave out `Content-Type` (the document policy does not name it).

**Files:**

- Create: `frontend/src/pages/agreements/ActionDialogs.tsx`
- Create: `frontend/src/pages/agreements/AgreementCard.tsx`
- Create: `frontend/src/pages/agreements/UploadDialog.tsx`
- Create: `frontend/src/pages/agreements/agreement-card.test.tsx`
- Create: `frontend/src/pages/agreements/labels.ts`
- Create: `frontend/src/pages/agreements/queries.ts`
- Create: `frontend/src/pages/agreements/upload.ts`
- Modify: `frontend/src/pages/listings/upload.test.ts`
- Modify: `frontend/src/pages/listings/upload.ts`
- Modify: `frontend/src/pages/tenancies/DraftManagement.tsx`
- Modify: `frontend/src/pages/tenancies/TenanciesCard.tsx`
- Modify: `frontend/src/pages/tenancies/TenancyDetail.tsx`
- Modify: `frontend/src/pages/tenancies/tenancies.test.tsx`
- Modify: `frontend/src/test/fixtures.ts`
- Modify: `frontend/src/test/handlers.ts`
- Modify: `frontend/src/ui/StatusBadge.tsx`

**Interfaces:**

- `pages/agreements/labels.ts`: `agreementStatus(status, audience, waitingForLandlord?)`, `DOCUMENT_TYPE_LABELS`, `SIGNER_STATUS_LABELS`, `PARTY_LABELS`, `FILE_KIND_LABELS`, `EVENT_LABELS`, `scanText`, `fileSize`.
- `pages/agreements/queries.ts`: `useTenancyAgreement`, `useAgreementEvents`, `useAgreementSaved`, `downloadFile`.
- `pages/agreements/upload.ts`: `MAX_BYTES`, `ACCEPT`, `fileError`, `uploadAgreementFile`.
- `AgreementCard({ tenancyId })`, `DownloadButton`, `UploadAgreementDialog`, `UploadSignedDialog`, `UploadExecutedDialog`, `ReleaseDialog`, `ReasonDialog`, `CompleteDialog`.
- `s3Upload.post(upload, file, onProgress, { sendContentType = true } = {})`.
- Test fixtures: `agreementFixture`, `agreementFileFixture`, `agreementSignerFixture`, `agreementListItem`; role permissions gain the agreement keys.

- [ ] **Step 1: Write the tests**

New file `frontend/src/pages/agreements/agreement-card.test.tsx`:

````tsx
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
  renderWithProviders(<AppRoutes />, { route: "/tenancies/t-riverside" });
  const card = await screen.findByRole("region", { name: "Agreement" });
  expect(await within(card).findByText("Awaiting agency upload")).toBeInTheDocument();
  expect(screen.getByText("The tenancy agreement must be completed before the tenancy can start.")).toBeInTheDocument();
  expect(screen.getByRole("button", { name: "Activate tenancy" })).toBeDisabled();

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
  renderWithProviders(<AppRoutes />, { route: "/tenancies/t-riverside" });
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
  renderWithProviders(<AppRoutes />, { route: "/tenancies/t-riverside" });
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
  renderWithProviders(<AppRoutes />, { route: "/tenancies/t-riverside" });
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
  renderWithProviders(<AppRoutes />, { route: "/tenancies/t-riverside" });
  const card = await screen.findByRole("region", { name: "Agreement" });
  expect(await within(card).findByText("Waiting for landlord approval")).toBeInTheDocument();
  expect(within(card).getByRole("button", { name: "Download Agreement 1" })).toBeInTheDocument();
  expect(within(card).queryByRole("button", { name: "Send for signature" })).toBeNull();
  await userEvent.click(within(card).getByRole("button", { name: "Approve agreement" }));
  expect(await screen.findByRole("status")).toHaveTextContent("Agreement approved");
  expect(approved).toBe(true);
});
````

Diff for `frontend/src/pages/listings/upload.test.ts`:

````diff
diff --git a/frontend/src/pages/listings/upload.test.ts b/frontend/src/pages/listings/upload.test.ts
index 49eb213..6437182 100644
--- a/frontend/src/pages/listings/upload.test.ts
+++ b/frontend/src/pages/listings/upload.test.ts
@@ -69,3 +69,12 @@ test("rejects on abort and timeout, and honours a lower-case content-type field"
   FakeXhr.last!.ontimeout?.();
   await expect(slow).rejects.toBeInstanceOf(UploadError);
 });
+
+test("leaves the content type out when the policy does not name it", async () => {
+  const done = s3Upload.post({ url: "https://bucket.test/", fields: { key: "incoming/a/b/u" } }, file, () => {}, { sendContentType: false });
+  const xhr = FakeXhr.last!;
+  expect([...xhr.body!.keys()]).toEqual(["key", "file"]);
+  xhr.status = 204;
+  xhr.onload?.();
+  await done;
+});
````

Diff for `frontend/src/pages/tenancies/tenancies.test.tsx`:

````diff
diff --git a/frontend/src/pages/tenancies/tenancies.test.tsx b/frontend/src/pages/tenancies/tenancies.test.tsx
index beacff7..4c1e466 100644
--- a/frontend/src/pages/tenancies/tenancies.test.tsx
+++ b/frontend/src/pages/tenancies/tenancies.test.tsx
@@ -40,7 +40,9 @@ test("creates a draft tenancy with an existing tenant and an invited joint tenan
       return HttpResponse.json(tenancyFixture({ id: "t-new", status: "draft", property_id: "p-alder" }), { status: 201 });
     }),
   );
-  tenancyReturns(tenancyFixture({ id: "t-new", status: "draft", property_id: "p-alder", property_address: "15 Alder Court, London E14 9XY" }));
+  tenancyReturns(
+    tenancyFixture({ id: "t-new", status: "draft", property_id: "p-alder", property_address: "15 Alder Court, London E14 9XY", agreement_status: null }),
+  );
   renderWithProviders(<AppRoutes />, { route: "/tenancies/new?property=p-alder" });
   expect(await screen.findByRole("heading", { level: 1, name: "New tenancy" })).toBeInTheDocument();
   expect(await screen.findByText("15 Alder Court, London E14 9XY")).toBeInTheDocument();
@@ -300,7 +302,7 @@ test("delete draft is hidden for active tenancies and for people who cannot mana
 
 test("cancelling the delete confirmation sends nothing", async () => {
   signIn("agency_admin");
-  tenancyReturns(tenancyFixture({ status: "draft" }));
+  tenancyReturns(tenancyFixture({ status: "draft" , agreement_status: "awaiting_agency_upload"}));
   let calls = 0;
   server.use(
     http.delete("*/api/v1/tenancies/t-riverside", () => {
@@ -319,7 +321,7 @@ test("cancelling the delete confirmation sends nothing", async () => {
 
 test("deleting a draft returns to the property", async () => {
   signIn("agency_admin");
-  tenancyReturns(tenancyFixture({ status: "draft", property_id: "p-alder" }));
+  tenancyReturns(tenancyFixture({ status: "draft", property_id: "p-alder" , agreement_status: "awaiting_agency_upload"}));
   let calls = 0;
   server.use(
     http.delete("*/api/v1/tenancies/t-riverside", () => {
@@ -338,7 +340,7 @@ test("deleting a draft returns to the property", async () => {
 
 test("a refused delete shows the server's reason", async () => {
   signIn("agency_admin");
-  tenancyReturns(tenancyFixture({ status: "draft" }));
+  tenancyReturns(tenancyFixture({ status: "draft" , agreement_status: "awaiting_agency_upload"}));
   server.use(
     http.delete("*/api/v1/tenancies/t-riverside", () =>
       HttpResponse.json({ type: "conflict", title: "Conflict", status: 409, detail: "Only a draft tenancy can be deleted" }, { status: 409 }),
````

- [ ] **Step 2: Run them and see them fail**

```bash
export PATH="$HOME/.nvm/versions/node/v20.11.1/bin:$PATH" && cd frontend && npx vitest run src/pages/agreements src/pages/tenancies src/pages/listings/upload.test.ts
```

Expected: `agreement-card.test.tsx` cannot resolve `../listings/upload` options and finds no "Agreement" region; the type-check fails on the new fixture fields until the fixtures change.

- [ ] **Step 3: Implement**

New file `frontend/src/pages/agreements/ActionDialogs.tsx`:

````tsx
import { useMutation } from "@tanstack/react-query";
import { useState } from "react";
import { api } from "@/api/client";
import { fieldErrors, unwrap } from "@/api/errors";
import { Button, CheckboxField, Dialog, FormError, SelectField, TextArea, TextField, useToast } from "@/ui";
import { FILE_KIND_LABELS } from "./labels";
import { useAgreementSaved, type AgreementOut, type AgreementSignerOut } from "./queries";

const MAX_OTHERS = 5;

/** Spec section 6, step 4: choose who else signs, then release to the tenants. */
export function ReleaseDialog({ agreement, onClose }: { agreement: AgreementOut; onClose: () => void }) {
  const saved = useAgreementSaved(agreement.tenancy_id);
  const toast = useToast();
  const [landlords, setLandlords] = useState<string[]>([]);
  const [others, setOthers] = useState<string[]>([]);
  const [other, setOther] = useState("");
  const release = useMutation({
    mutationFn: async () =>
      unwrap(
        await api.POST("/api/v1/agreements/{agreement_id}/release", {
          params: { path: { agreement_id: agreement.id } },
          body: { landlord_user_ids: landlords, other_parties: others },
        }),
      ),
    onSuccess: async (updated) => {
      await saved(updated);
      toast.show("Agreement sent for signature");
      onClose();
    },
  });
  const toggle = (id: string, on: boolean) => setLandlords((prev) => (on ? [...prev, id] : prev.filter((x) => x !== id)));
  const addOther = () => {
    const name = other.trim();
    if (name && others.length < MAX_OTHERS) setOthers([...others, name]);
    setOther("");
  };
  return (
    <Dialog
      open
      title="Send for signature"
      onClose={onClose}
      actions={
        <>
          <Button variant="secondary" onClick={onClose}>Cancel</Button>
          <Button loading={release.isPending} onClick={() => release.mutate()}>Send to tenants</Button>
        </>
      }
    >
      <div className="space-y-3">
        <p>Every tenant on the tenancy signs. Tenants with an account get an email; for anyone without one you can upload their signed copy yourself.</p>
        {agreement.landlord_choices.length > 0 && (
          <fieldset>
            <legend className="text-sm font-semibold text-navy">Landlords who must also sign</legend>
            {agreement.landlord_choices.map((l) => (
              <CheckboxField key={l.user_id} label={l.name} name={`landlord-${l.user_id}`} checked={landlords.includes(l.user_id)} onChange={(on) => toggle(l.user_id, on)} />
            ))}
          </fieldset>
        )}
        <div>
          <TextField label="Other party who must sign (optional)" name="other_party" value={other} onChange={setOther} maxLength={120} hint="For example: a guarantor. Their signed copy is uploaded by you." />
          <Button variant="secondary" className="mt-2" disabled={!other.trim() || others.length >= MAX_OTHERS} onClick={addOther}>Add party</Button>
          {others.length > 0 && (
            <ul className="mt-2 space-y-1">
              {others.map((name, i) => (
                <li key={`${i}-${name}`} className="flex items-center justify-between rounded-xl bg-surface px-3 py-2 text-sm text-navy">
                  {name}
                  <button type="button" className="text-xs font-semibold text-red-700" aria-label={`Remove ${name}`} onClick={() => setOthers(others.filter((_, j) => j !== i))}>Remove</button>
                </li>
              ))}
            </ul>
          )}
        </div>
        <FormError error={release.error} fallback="Could not send the agreement. Please try again." />
      </div>
    </Dialog>
  );
}

/** A reason dialog: asking a signer for a correction, or cancelling the agreement. */
export function ReasonDialog({
  agreement,
  signer,
  onClose,
}: {
  agreement: AgreementOut;
  signer?: AgreementSignerOut;
  onClose: () => void;
}) {
  const saved = useAgreementSaved(agreement.tenancy_id);
  const toast = useToast();
  const [reason, setReason] = useState("");
  const [clientError, setClientError] = useState<string | undefined>();
  const send = useMutation({
    mutationFn: async () => {
      const body = { reason: reason.trim() };
      if (signer) {
        return unwrap(
          await api.POST("/api/v1/agreements/{agreement_id}/signers/{signer_id}/correction", {
            params: { path: { agreement_id: agreement.id, signer_id: signer.id } },
            body,
          }),
        );
      }
      return unwrap(await api.POST("/api/v1/agreements/{agreement_id}/cancel", { params: { path: { agreement_id: agreement.id } }, body }));
    },
    onSuccess: async (updated) => {
      await saved(updated);
      toast.show(signer ? "Correction requested" : "Agreement cancelled");
      onClose();
    },
  });
  const submit = () => {
    const missing = reason.trim() ? undefined : "Enter a reason";
    setClientError(missing);
    if (!missing) send.mutate();
  };
  return (
    <Dialog
      open
      title={signer ? `Ask ${signer.name} for a correction` : "Cancel this agreement?"}
      onClose={onClose}
      actions={
        <>
          <Button variant="secondary" onClick={onClose}>{signer ? "Cancel" : "Keep it"}</Button>
          <Button variant={signer ? "primary" : "destructive"} loading={send.isPending} onClick={submit}>
            {signer ? "Ask for a correction" : "Cancel agreement"}
          </Button>
        </>
      }
    >
      <div className="space-y-3">
        <p>
          {signer
            ? "They are told what to fix and upload a new copy. Their earlier upload is kept."
            : "Every file stays in the history. While the tenancy is a draft, a new agreement is started straight away."}
        </p>
        <TextArea
          label="Reason"
          name="reason"
          value={reason}
          onChange={setReason}
          maxLength={500}
          rows={3}
          hint={signer ? "For example: page 3 is not signed, or the scan is unreadable" : undefined}
          error={clientError ?? fieldErrors(send.error).reason}
          required
        />
        <FormError error={send.error} fallback="Could not save. Please try again." />
      </div>
    </Dialog>
  );
}

/** Spec section 3: completion needs the executed copy, uploaded or an accepted signed copy. */
export function CompleteDialog({ agreement, onClose }: { agreement: AgreementOut; onClose: () => void }) {
  const saved = useAgreementSaved(agreement.tenancy_id);
  const toast = useToast();
  const accepted = new Set(agreement.signers.filter((s) => s.status === "accepted").map((s) => s.current_file_id));
  const choices = agreement.files.filter((f) => f.scan_status === "clean" && (f.kind === "executed" || accepted.has(f.id)));
  const [fileId, setFileId] = useState(choices[choices.length - 1]?.id ?? "");
  const complete = useMutation({
    mutationFn: async () =>
      unwrap(
        await api.POST("/api/v1/agreements/{agreement_id}/complete", {
          params: { path: { agreement_id: agreement.id } },
          body: { executed_file_id: fileId },
        }),
      ),
    onSuccess: async (updated) => {
      await saved(updated);
      toast.show("Agreement completed");
      onClose();
    },
  });
  return (
    <Dialog
      open
      title="Mark the agreement completed"
      onClose={onClose}
      actions={
        <>
          <Button variant="secondary" onClick={onClose}>Cancel</Button>
          <Button loading={complete.isPending} disabled={!fileId} onClick={() => complete.mutate()}>Mark completed</Button>
        </>
      }
    >
      <div className="space-y-3">
        <p>Choose the final executed copy. Tenants and landlords can then download it, and the tenancy can be activated.</p>
        {choices.length > 0 ? (
          <SelectField
            label="Executed copy"
            name="executed_file_id"
            value={fileId}
            onChange={setFileId}
            options={choices.map((f) => ({ value: f.id, label: `${FILE_KIND_LABELS[f.kind]} ${f.version_no}: ${f.display_filename}` }))}
          />
        ) : (
          <p className="font-semibold text-navy">Upload the executed copy first.</p>
        )}
        <FormError error={complete.error} fallback="Could not complete the agreement. Please try again." />
      </div>
    </Dialog>
  );
}
````

New file `frontend/src/pages/agreements/AgreementCard.tsx`:

````tsx
import { useMutation } from "@tanstack/react-query";
import { useState } from "react";
import { api } from "@/api/client";
import { errorText, isNotFound, unwrap } from "@/api/errors";
import { formatDate, formatDateTime } from "@/lib/format";
import { Badge, Button, Card, LoadError, Spinner, useToast } from "@/ui";
import { CompleteDialog, ReasonDialog, ReleaseDialog } from "./ActionDialogs";
import { EVENT_LABELS, FILE_KIND_LABELS, PARTY_LABELS, SIGNER_STATUS_LABELS, agreementStatus, fileSize, scanText } from "./labels";
import { downloadFile, useAgreementEvents, useAgreementSaved, useTenancyAgreement, type AgreementFileOut, type AgreementOut, type AgreementSignerOut } from "./queries";
import { UploadAgreementDialog, UploadExecutedDialog, UploadSignedDialog } from "./UploadDialog";

type Open =
  | { kind: "upload" | "release" | "complete" | "cancel" | "executed" }
  | { kind: "signed" | "correction"; signer: AgreementSignerOut }
  | null;

const STEPS = [
  ["Upload", ["awaiting_agency_upload"]],
  ["Approve and release", ["agency_draft_uploaded"]],
  ["Tenants sign", ["awaiting_tenant_signature", "correction_requested"]],
  ["Review", ["signed_document_received", "under_agency_review", "awaiting_other_signature"]],
  ["Completed", ["completed"]],
] as const;

function Steps({ status }: { status: AgreementOut["status"] }) {
  const current = STEPS.findIndex(([, statuses]) => (statuses as readonly string[]).includes(status));
  return (
    <ol aria-label="Agreement steps" className="flex flex-wrap gap-2 text-xs">
      {STEPS.map(([name], i) => (
        <li key={name} aria-current={i === current ? "step" : undefined} className={`rounded-full px-2.5 py-1 font-semibold ${i < current ? "bg-green-50 text-success" : i === current ? "bg-primary-soft text-primary-dark" : "bg-surface text-body"}`}>
          {name}
        </li>
      ))}
    </ol>
  );
}

export function DownloadButton({ agreement, file, label }: { agreement: AgreementOut; file: AgreementFileOut; label?: string }) {
  const toast = useToast();
  const saved = useAgreementSaved(agreement.tenancy_id);
  const download = useMutation({
    mutationFn: () => downloadFile(agreement.id, file.id),
    onSuccess: () => saved(),
    onError: (e) => toast.show(errorText(e, "Could not download the file"), "error"),
  });
  const blocked = scanText(file.scan_status, file.purged);
  if (!file.can_download) return blocked ? <span className="text-xs text-body">{blocked}</span> : null;
  return (
    <Button variant="secondary" loading={download.isPending} aria-label={`Download ${label ?? file.display_filename}`} onClick={() => download.mutate()}>
      Download
    </Button>
  );
}

function SignerRow({ signer, onOpen, review }: { signer: AgreementSignerOut; onOpen: (o: Open) => void; review: (s: AgreementSignerOut) => void }) {
  const [text, tone] = SIGNER_STATUS_LABELS[signer.status];
  return (
    <li aria-label={signer.name} className="flex flex-col gap-2 py-2.5 md:flex-row md:items-center">
      <div className="min-w-0 flex-1">
        <p className="truncate text-sm font-semibold text-navy">{signer.name}</p>
        <p className="text-xs text-body">
          {PARTY_LABELS[signer.party]}
          {!signer.has_account && signer.party === "tenant" ? " · no account yet" : ""}
        </p>
        {signer.correction_reason && <p className="text-xs text-red-700">Correction: {signer.correction_reason}</p>}
      </div>
      <Badge tone={tone}>{text}</Badge>
      <div className="flex flex-wrap gap-2">
        {signer.can_upload && !signer.is_me && (
          <Button variant="secondary" onClick={() => onOpen({ kind: "signed", signer })}>Upload for them</Button>
        )}
        {signer.can_upload && signer.is_me && <Button onClick={() => onOpen({ kind: "signed", signer })}>Upload signed copy</Button>}
        {signer.can_accept && <Button onClick={() => review(signer)}>Accept</Button>}
        {signer.can_request_correction && (
          <Button variant="secondary" onClick={() => onOpen({ kind: "correction", signer })}>Ask for a correction</Button>
        )}
      </div>
    </li>
  );
}

function Files({ agreement }: { agreement: AgreementOut }) {
  if (agreement.files.length === 0) return null;
  const names = new Map(agreement.signers.map((s) => [s.id, s.name]));
  return (
    <div>
      <h3 className="mb-1 text-sm font-semibold text-navy">Versions and copies</h3>
      <ul className="divide-y divide-surface">
        {[...agreement.files].reverse().map((f) => {
          const kind = `${FILE_KIND_LABELS[f.kind]} ${f.version_no}`;
          return (
            <li key={f.id} aria-label={kind} className="flex flex-wrap items-center gap-2 py-2">
              <div className="min-w-0 flex-1">
                <p className="truncate text-sm text-navy">
                  <span className="font-semibold">{kind}</span>
                  {f.version_label ? ` (${f.version_label})` : ""}
                  {f.display_filename ? `: ${f.display_filename}` : ""}
                </p>
                <p className="text-xs text-body">
                  {[
                    f.signer_id ? names.get(f.signer_id) : null,
                    `by ${f.uploaded_by_name}`,
                    formatDateTime(f.created_at),
                    fileSize(f.size_bytes),
                    f.on_behalf ? `on their behalf${f.on_behalf_reason ? `: ${f.on_behalf_reason}` : ""}` : null,
                  ]
                    .filter(Boolean)
                    .join(" · ")}
                </p>
              </div>
              {f.is_current && <Badge tone="blue">Current</Badge>}
              {f.id === agreement.executed_file_id && <Badge tone="green">Executed copy</Badge>}
              <DownloadButton agreement={agreement} file={f} label={kind} />
            </li>
          );
        })}
      </ul>
    </div>
  );
}

function Timeline({ agreement }: { agreement: AgreementOut }) {
  const [open, setOpen] = useState(false);
  const events = useAgreementEvents(agreement.id, open);
  return (
    <div>
      <Button variant="ghost" aria-expanded={open} onClick={() => setOpen(!open)}>{open ? "Hide history" : "Show history"}</Button>
      {open &&
        (events.isPending ? (
          <Spinner />
        ) : events.isError ? (
          <LoadError error={events.error} thing="history" />
        ) : (
          <ol aria-label="Agreement history" className="mt-2 space-y-1 text-xs text-body">
            {events.data.map((e) => (
              <li key={e.id}>
                <span className="font-semibold text-navy">{EVENT_LABELS[e.action]}</span>
                {e.actor_name ? ` by ${e.actor_name}` : ""} · {formatDateTime(e.created_at)}
                {e.reason ? `: ${e.reason}` : ""}
              </li>
            ))}
          </ol>
        ))}
    </div>
  );
}

function Body({ agreement }: { agreement: AgreementOut }) {
  const toast = useToast();
  const saved = useAgreementSaved(agreement.tenancy_id);
  const [open, setOpen] = useState<Open>(null);
  const path = { agreement_id: agreement.id };
  const action = useMutation({
    mutationFn: async (what: { kind: "approve" | "review" } | { kind: "accept"; signer: AgreementSignerOut }) => {
      if (what.kind === "accept") {
        return unwrap(await api.POST("/api/v1/agreements/{agreement_id}/signers/{signer_id}/accept", { params: { path: { ...path, signer_id: what.signer.id } } }));
      }
      if (what.kind === "approve") return unwrap(await api.POST("/api/v1/agreements/{agreement_id}/approve", { params: { path } }));
      return unwrap(await api.POST("/api/v1/agreements/{agreement_id}/review", { params: { path } }));
    },
    onSuccess: async (updated, what) => {
      await saved(updated);
      toast.show(what.kind === "approve" ? "Agreement approved" : what.kind === "review" ? "Review started" : "Signed copy accepted");
    },
    onError: async (e) => {
      toast.show(errorText(e, "Could not save. Please try again."), "error");
      await saved();
    },
  });
  const [text, tone] = agreementStatus(agreement.status, "staff", agreement.waiting_for_landlord);
  const canExecuted = agreement.can_complete && !agreement.files.some((f) => f.kind === "executed");
  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center gap-2">
        <Badge tone={tone}>{text}</Badge>
        {agreement.title && <span className="text-sm font-semibold text-navy">{agreement.title}</span>}
        {agreement.signing_deadline && <span className="text-xs text-body">Sign by {formatDate(agreement.signing_deadline)}</span>}
      </div>
      {agreement.status !== "cancelled" && <Steps status={agreement.status} />}
      {agreement.status === "cancelled" && agreement.cancel_reason && <p className="text-sm text-body">Cancelled: {agreement.cancel_reason}</p>}
      {agreement.status === "awaiting_agency_upload" && agreement.can_upload_unsigned && (
        <p className="text-sm text-body">Upload the agreement you have chosen for this tenancy. The platform stores and routes it; it does not check it against local law.</p>
      )}
      {agreement.can_approve && <p className="text-sm text-body">The agency needs your approval before the agreement goes to the tenants. Download and read it first.</p>}
      <div className="flex flex-wrap gap-2">
        {agreement.can_upload_unsigned && (
          <Button variant={agreement.status === "awaiting_agency_upload" ? "primary" : "secondary"} onClick={() => setOpen({ kind: "upload" })}>
            {agreement.files.some((f) => f.kind === "unsigned") ? "Upload new version" : "Upload agreement"}
          </Button>
        )}
        {agreement.can_approve && <Button loading={action.isPending} onClick={() => action.mutate({ kind: "approve" })}>Approve agreement</Button>}
        {agreement.can_release && <Button onClick={() => setOpen({ kind: "release" })}>Send for signature</Button>}
        {agreement.can_start_review && <Button loading={action.isPending} onClick={() => action.mutate({ kind: "review" })}>Start review</Button>}
        {canExecuted && <Button variant="secondary" onClick={() => setOpen({ kind: "executed" })}>Upload executed copy</Button>}
        {agreement.can_complete && <Button onClick={() => setOpen({ kind: "complete" })}>Mark completed</Button>}
        {agreement.can_cancel && <Button variant="destructive" onClick={() => setOpen({ kind: "cancel" })}>Cancel agreement</Button>}
      </div>
      {agreement.signers.length > 0 && (
        <div>
          <h3 className="mb-1 text-sm font-semibold text-navy">Signers</h3>
          <ul className="divide-y divide-surface">
            {agreement.signers.map((s) => (
              <SignerRow key={s.id} signer={s} onOpen={setOpen} review={(signer) => action.mutate({ kind: "accept", signer })} />
            ))}
          </ul>
        </div>
      )}
      <Files agreement={agreement} />
      <Timeline agreement={agreement} />
      {open?.kind === "upload" && <UploadAgreementDialog agreement={agreement} onClose={() => setOpen(null)} />}
      {open?.kind === "release" && <ReleaseDialog agreement={agreement} onClose={() => setOpen(null)} />}
      {open?.kind === "complete" && <CompleteDialog agreement={agreement} onClose={() => setOpen(null)} />}
      {open?.kind === "executed" && <UploadExecutedDialog agreement={agreement} onClose={() => setOpen(null)} />}
      {open?.kind === "cancel" && <ReasonDialog agreement={agreement} onClose={() => setOpen(null)} />}
      {open?.kind === "correction" && <ReasonDialog agreement={agreement} signer={open.signer} onClose={() => setOpen(null)} />}
      {open?.kind === "signed" && <UploadSignedDialog agreement={agreement} signer={open.signer} onClose={() => setOpen(null)} />}
    </div>
  );
}

/** Tenancy detail (agency, owner and landlords): the agreement card of spec section 10. */
export function AgreementCard({ tenancyId }: { tenancyId: string }) {
  const query = useTenancyAgreement(tenancyId);
  if (query.isError && isNotFound(query.error)) return null; // a tenancy from before agreements
  return (
    <Card title="Agreement">
      {query.isPending ? <Spinner /> : query.isError ? <LoadError error={query.error} thing="agreement" /> : <Body agreement={query.data} />}
    </Card>
  );
}
````

New file `frontend/src/pages/agreements/UploadDialog.tsx`:

````tsx
import { useMutation } from "@tanstack/react-query";
import { useId, useState } from "react";
import { fieldErrors, type FieldErrors } from "@/api/errors";
import { JURISDICTION_LABELS, toOptions } from "@/lib/labels";
import { todayIso } from "@/lib/format";
import { Button, CheckboxField, DateField, Dialog, FormError, SelectField, TextField, useToast } from "@/ui";
import { DOCUMENT_TYPE_LABELS } from "./labels";
import { useAgreementSaved, type AgreementOut, type AgreementSignerOut } from "./queries";
import { ACCEPT, fileError, uploadAgreementFile, type FileKind } from "./upload";

function FileInput({ kind, onChange, error }: { kind: FileKind; onChange: (f: File | null) => void; error?: string }) {
  const id = useId();
  const errorId = `${id}-error`;
  return (
    <div>
      <label htmlFor={id} className="mb-1 block text-sm font-semibold text-navy">File</label>
      <input
        id={id}
        type="file"
        accept={ACCEPT[kind]}
        aria-invalid={error ? true : undefined}
        aria-describedby={error ? errorId : undefined}
        onChange={(e) => onChange(e.target.files?.[0] ?? null)}
        className="block w-full text-sm text-body file:mr-3 file:h-11 file:rounded-xl file:border-0 file:bg-primary-soft file:px-4 file:font-semibold file:text-primary-dark"
      />
      <p className="mt-1 text-xs text-body">{kind === "signed" ? "PDF, JPEG or PNG, up to 20 MB." : "PDF or Word (DOCX), up to 20 MB."}</p>
      {error && <p id={errorId} className="mt-1 text-xs font-semibold text-red-700">{error}</p>}
    </div>
  );
}

function Progress({ percent }: { percent: number | null }) {
  if (percent === null) return null;
  return (
    <div role="progressbar" aria-label="Upload progress" aria-valuemin={0} aria-valuemax={100} aria-valuenow={percent} className="h-2 w-full rounded-full bg-surface">
      <div className="h-2 rounded-full bg-primary" style={{ width: `${percent}%` }} />
    </div>
  );
}

/** Spec section 10: file, title, type, jurisdiction, version label, deadline and the
 * responsibility confirmation. A new version needs approval and signatures again. */
export function UploadAgreementDialog({ agreement, onClose }: { agreement: AgreementOut; onClose: () => void }) {
  const saved = useAgreementSaved(agreement.tenancy_id);
  const toast = useToast();
  const isNewVersion = agreement.files.some((f) => f.kind === "unsigned");
  const [file, setFile] = useState<File | null>(null);
  const [title, setTitle] = useState(agreement.title ?? "");
  const [documentType, setDocumentType] = useState<string>(agreement.document_type ?? "tenancy_agreement");
  const [jurisdiction, setJurisdiction] = useState<string>(agreement.jurisdiction);
  const [versionLabel, setVersionLabel] = useState("");
  const [deadline, setDeadline] = useState(agreement.signing_deadline ?? "");
  const [confirmed, setConfirmed] = useState(false);
  const [progress, setProgress] = useState<number | null>(null);
  const [clientErrors, setClientErrors] = useState<FieldErrors>({});
  const upload = useMutation({
    mutationFn: () =>
      uploadAgreementFile(
        agreement.id,
        file as File,
        {
          kind: "unsigned",
          title: title.trim(),
          document_type: documentType as AgreementOut["document_type"] & string,
          jurisdiction: jurisdiction as AgreementOut["jurisdiction"],
          version_label: versionLabel.trim() || null,
          signing_deadline: deadline || null,
          responsibility_confirmed: confirmed,
        },
        setProgress,
      ),
    onSuccess: async (updated) => {
      await saved(updated);
      toast.show(isNewVersion ? "New version uploaded" : "Agreement uploaded");
      onClose();
    },
    onError: () => setProgress(null),
  });
  const errors = { ...fieldErrors(upload.error), ...clientErrors };
  const submit = () => {
    const found: FieldErrors = {};
    const bad = fileError(file, "unsigned");
    if (bad) found.file = bad;
    if (!title.trim()) found.title = "Enter a title";
    if (!confirmed) found.responsibility_confirmed = "Confirm that you are responsible for choosing a suitable agreement";
    setClientErrors(found);
    if (Object.keys(found).length === 0) upload.mutate();
  };
  return (
    <Dialog
      open
      title={isNewVersion ? "Upload a new version" : "Upload the agreement"}
      onClose={onClose}
      actions={
        <>
          <Button variant="secondary" onClick={onClose}>Cancel</Button>
          <Button loading={upload.isPending} onClick={submit}>Upload</Button>
        </>
      }
    >
      <div className="space-y-3">
        {isNewVersion && <p>Everyone signs again: earlier versions and signed copies stay in the history.</p>}
        <FileInput kind="unsigned" onChange={setFile} error={errors.file ?? errors.upload_id} />
        <TextField label="Title" name="title" value={title} onChange={setTitle} maxLength={200} error={errors.title} required />
        <SelectField label="Document type" name="document_type" value={documentType} onChange={setDocumentType} options={toOptions(DOCUMENT_TYPE_LABELS)} />
        <SelectField label="Jurisdiction" name="jurisdiction" value={jurisdiction} onChange={setJurisdiction} options={toOptions(JURISDICTION_LABELS)} hint="Taken from the property. For your records only: the platform does not check the agreement against local law." />
        <TextField label="Version label (optional)" name="version_label" value={versionLabel} onChange={setVersionLabel} maxLength={50} hint="For example: v2, with the new rent" />
        <DateField label="Sign by (optional)" name="signing_deadline" value={deadline} min={todayIso()} onChange={setDeadline} />
        <CheckboxField
          label="I confirm we are responsible for choosing a suitable agreement for this tenancy"
          name="responsibility_confirmed"
          checked={confirmed}
          onChange={setConfirmed}
        />
        {errors.responsibility_confirmed && <p className="text-xs font-semibold text-red-700">{errors.responsibility_confirmed}</p>}
        <Progress percent={progress} />
        <FormError error={upload.error} fallback="Could not upload the agreement. Please try again." />
      </div>
    </Dialog>
  );
}

/** A signed copy: the signer's own, or one sent on their behalf (with the reason). */
export function UploadSignedDialog({
  agreement,
  signer,
  onClose,
  title = "Upload your signed copy",
}: {
  agreement: AgreementOut;
  signer: AgreementSignerOut;
  onClose: () => void;
  title?: string;
}) {
  const saved = useAgreementSaved(agreement.tenancy_id);
  const toast = useToast();
  const onBehalf = !signer.is_me;
  const [file, setFile] = useState<File | null>(null);
  const [reason, setReason] = useState("");
  const [progress, setProgress] = useState<number | null>(null);
  const [clientErrors, setClientErrors] = useState<FieldErrors>({});
  const upload = useMutation({
    mutationFn: () =>
      uploadAgreementFile(
        agreement.id,
        file as File,
        { kind: "signed", signer_id: signer.id, on_behalf_reason: onBehalf ? reason.trim() : null },
        setProgress,
      ),
    onSuccess: async (updated) => {
      await saved(updated);
      toast.show("Signed copy uploaded");
      onClose();
    },
    onError: () => setProgress(null),
  });
  const errors = { ...fieldErrors(upload.error), ...clientErrors };
  const submit = () => {
    const found: FieldErrors = {};
    const bad = fileError(file, "signed");
    if (bad) found.file = bad;
    if (onBehalf && !reason.trim()) found.on_behalf_reason = "Say why you are uploading this on their behalf";
    setClientErrors(found);
    if (Object.keys(found).length === 0) upload.mutate();
  };
  return (
    <Dialog
      open
      title={onBehalf ? `Upload a signed copy for ${signer.name}` : title}
      onClose={onClose}
      actions={
        <>
          <Button variant="secondary" onClick={onClose}>Cancel</Button>
          <Button loading={upload.isPending} onClick={submit}>Upload</Button>
        </>
      }
    >
      <div className="space-y-3">
        {!onBehalf && <p>Uploading your signed copy is not the same as the agreement being complete: it is checked first, and you will be told if anything needs correcting.</p>}
        <FileInput kind="signed" onChange={setFile} error={errors.file ?? errors.upload_id} />
        {onBehalf && (
          <TextField label="Why are you uploading it for them?" name="on_behalf_reason" value={reason} onChange={setReason} maxLength={500} error={errors.on_behalf_reason} hint="For example: signed on paper at our office" required />
        )}
        <Progress percent={progress} />
        <FormError error={upload.error} fallback="Could not upload the signed copy. Please try again." />
      </div>
    </Dialog>
  );
}

/** Spec section 6, step 9: an executed copy uploaded now (or chosen from the accepted copies). */
export function UploadExecutedDialog({ agreement, onClose }: { agreement: AgreementOut; onClose: () => void }) {
  const saved = useAgreementSaved(agreement.tenancy_id);
  const [file, setFile] = useState<File | null>(null);
  const [progress, setProgress] = useState<number | null>(null);
  const [clientError, setClientError] = useState<string | undefined>();
  const upload = useMutation({
    mutationFn: () => uploadAgreementFile(agreement.id, file as File, { kind: "executed" }, setProgress),
    onSuccess: async (updated) => {
      await saved(updated);
      onClose();
    },
    onError: () => setProgress(null),
  });
  const submit = () => {
    const bad = fileError(file, "executed");
    setClientError(bad ?? undefined);
    if (!bad) upload.mutate();
  };
  return (
    <Dialog
      open
      title="Upload the executed copy"
      onClose={onClose}
      actions={
        <>
          <Button variant="secondary" onClick={onClose}>Cancel</Button>
          <Button loading={upload.isPending} onClick={submit}>Upload</Button>
        </>
      }
    >
      <div className="space-y-3">
        <p>The final copy signed by everyone. You choose it as the executed copy in the next step.</p>
        <FileInput kind="executed" onChange={setFile} error={clientError ?? fieldErrors(upload.error).upload_id} />
        <Progress percent={progress} />
        <FormError error={upload.error} fallback="Could not upload the executed copy. Please try again." />
      </div>
    </Dialog>
  );
}
````

New file `frontend/src/pages/agreements/labels.ts`:

````ts
import type { components } from "@/api/schema";
import type { BadgeTone } from "@/ui";

type AgreementStatus = components["schemas"]["AgreementOut"]["status"];
export type Audience = "staff" | "tenant";

// The blueprint's status names (spec section 3), worded for the agency, landlords and owners.
const STAFF: Record<AgreementStatus, [string, BadgeTone]> = {
  awaiting_agency_upload: ["Awaiting agency upload", "amber"],
  agency_draft_uploaded: ["Agency draft uploaded", "blue"],
  awaiting_tenant_signature: ["Awaiting tenant signature", "amber"],
  signed_document_received: ["Signed document received", "blue"],
  under_agency_review: ["Under agency review", "blue"],
  correction_requested: ["Correction requested", "red"],
  awaiting_other_signature: ["Awaiting other signature", "amber"],
  completed: ["Completed", "green"],
  cancelled: ["Cancelled", "gray"],
};

// What a tenant sees (spec section 10): plain words about their part.
const TENANT: Partial<Record<AgreementStatus, [string, BadgeTone]>> = {
  awaiting_agency_upload: ["Being prepared", "gray"],
  agency_draft_uploaded: ["Being prepared", "gray"],
  awaiting_tenant_signature: ["Ready to sign", "amber"],
  signed_document_received: ["Received", "blue"],
  under_agency_review: ["Under review", "blue"],
  correction_requested: ["Correction needed", "red"],
  awaiting_other_signature: ["Waiting for other signatures", "blue"],
};

export function agreementStatus(status: AgreementStatus, audience: Audience, waitingForLandlord = false): [string, BadgeTone] {
  if (audience === "staff" && waitingForLandlord) return ["Waiting for landlord approval", "amber"];
  return (audience === "tenant" ? TENANT[status] : undefined) ?? STAFF[status];
}

export const DOCUMENT_TYPE_LABELS: Record<string, string> = {
  tenancy_agreement: "Tenancy agreement",
  addendum: "Addendum",
  other: "Other document",
};

export const SIGNER_STATUS_LABELS: Record<string, [string, BadgeTone]> = {
  awaiting: ["Awaiting signed copy", "amber"],
  received: ["Received", "blue"],
  accepted: ["Accepted", "green"],
  correction_requested: ["Correction requested", "red"],
};

export const PARTY_LABELS: Record<string, string> = { tenant: "Tenant", landlord: "Landlord", other: "Other party" };

export const FILE_KIND_LABELS: Record<string, string> = {
  unsigned: "Agreement",
  signed: "Signed copy",
  executed: "Executed copy",
};

export const EVENT_LABELS: Record<string, string> = {
  upload_unsigned: "Agreement uploaded",
  landlord_approve: "Approved by the landlord",
  release: "Sent for signature",
  download: "Downloaded",
  upload_signed: "Signed copy uploaded",
  start_review: "Review started",
  accept: "Signed copy accepted",
  request_correction: "Correction requested",
  upload_other_signature: "Other signature uploaded",
  upload_executed: "Executed copy uploaded",
  complete: "Marked completed",
  cancel: "Cancelled",
};

/** Why a file cannot be downloaded, or null when it can (spec section 7). */
export function scanText(scan: string, purged: boolean): string | null {
  if (purged) return "Removed under the retention policy";
  if (scan === "pending") return "Checking the file...";
  if (scan === "infected" || scan === "failed") return "This file could not be accepted";
  return null;
}

export function fileSize(bytes: number): string {
  if (bytes < 1024 * 1024) return `${Math.max(1, Math.round(bytes / 1024))} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}
````

New file `frontend/src/pages/agreements/queries.ts`:

````ts
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "@/api/client";
import type { components } from "@/api/schema";
import { unwrap } from "@/api/errors";

export type AgreementOut = components["schemas"]["AgreementOut"];
export type AgreementFileOut = components["schemas"]["AgreementFileOut"];
export type AgreementSignerOut = components["schemas"]["AgreementSignerOut"];

const pending = (a: AgreementOut | undefined) => a?.files.some((f) => f.scan_status === "pending") ?? false;

/** The tenancy's agreement. While a file is being scanned it is fetched again every few
 * seconds (the API records GuardDuty's result when asked). */
export function useTenancyAgreement(tenancyId: string, enabled = true) {
  return useQuery({
    queryKey: ["agreement", "tenancy", tenancyId],
    enabled: enabled && tenancyId !== "",
    queryFn: async () =>
      unwrap(await api.GET("/api/v1/tenancies/{tenancy_id}/agreement", { params: { path: { tenancy_id: tenancyId } } })),
    refetchInterval: (q) => (pending(q.state.data) ? 4000 : false),
  });
}

export function useAgreementEvents(agreementId: string, enabled: boolean) {
  return useQuery({
    queryKey: ["agreement", "events", agreementId],
    enabled,
    queryFn: async () =>
      unwrap(await api.GET("/api/v1/agreements/{agreement_id}/events", { params: { path: { agreement_id: agreementId } } })),
  });
}

/** After any agreement change: the agreement itself, its events, lists and the tenancy. */
export function useAgreementSaved(tenancyId: string) {
  const queryClient = useQueryClient();
  return async (updated?: AgreementOut) => {
    if (updated) queryClient.setQueryData(["agreement", "tenancy", tenancyId], updated);
    await Promise.all([
      queryClient.invalidateQueries({ queryKey: ["agreement"] }),
      queryClient.invalidateQueries({ queryKey: ["agreements"] }),
      queryClient.invalidateQueries({ queryKey: ["tenancy", tenancyId] }),
      queryClient.invalidateQueries({ queryKey: ["tenancies"] }),
    ]);
  };
}

export async function downloadFile(agreementId: string, fileId: string): Promise<void> {
  const out = unwrap(
    await api.GET("/api/v1/agreements/{agreement_id}/files/{file_id}/download", {
      params: { path: { agreement_id: agreementId, file_id: fileId } },
    }),
  );
  window.location.assign(out.url);
}
````

New file `frontend/src/pages/agreements/upload.ts`:

````ts
import { api } from "@/api/client";
import type { components } from "@/api/schema";
import { ApiError, unwrap } from "@/api/errors";
import { s3Upload, UploadError } from "../listings/upload";

type ConfirmIn = components["schemas"]["ConfirmIn"];
type AgreementOut = components["schemas"]["AgreementOut"];
export type FileKind = ConfirmIn["kind"];

export const MAX_BYTES = 20 * 1024 * 1024;
export const ACCEPT: Record<FileKind, string> = {
  unsigned: ".pdf,.docx,application/pdf,application/vnd.openxmlformats-officedocument.wordprocessingml.document",
  executed: ".pdf,.docx,application/pdf,application/vnd.openxmlformats-officedocument.wordprocessingml.document",
  signed: ".pdf,.jpg,.jpeg,.png,application/pdf,image/jpeg,image/png",
};
const EXTENSIONS: Record<FileKind, string[]> = {
  unsigned: ["pdf", "docx"],
  executed: ["pdf", "docx"],
  signed: ["pdf", "jpg", "jpeg", "png"],
};

/** Quick checks before uploading (the API checks the real format again). */
export function fileError(file: File | null, kind: FileKind): string | null {
  if (!file) return "Choose a file";
  const ext = file.name.toLowerCase().split(".").pop() ?? "";
  if (!EXTENSIONS[kind].includes(ext)) {
    return kind === "signed" ? "Upload the signed copy as a PDF, JPEG or PNG file" : "Upload the agreement as a PDF or Word (DOCX) file";
  }
  if (file.size === 0 || file.size > MAX_BYTES) return "The file must be 20 MB or smaller";
  return null;
}

/** Presign, send the bytes straight to storage, then confirm with the details. */
export async function uploadAgreementFile(
  agreementId: string,
  file: File,
  details: Omit<ConfirmIn, "upload_id" | "filename" | "responsibility_confirmed"> & { responsibility_confirmed?: boolean },
  onProgress: (percent: number) => void,
): Promise<AgreementOut> {
  const path = { agreement_id: agreementId };
  const start = unwrap(
    await api.POST("/api/v1/agreements/{agreement_id}/files/presign", {
      params: { path },
      body: { kind: details.kind, signer_id: details.signer_id ?? null },
    }),
  );
  try {
    await s3Upload.post(start.upload, file, onProgress, { sendContentType: false });
  } catch (e) {
    if (e instanceof UploadError) {
      throw new ApiError({ type: "upload-failed", title: "Upload failed", status: 0, detail: "The upload did not finish. Check your connection and try again." });
    }
    throw e;
  }
  return unwrap(
    await api.POST("/api/v1/agreements/{agreement_id}/files", {
      params: { path },
      body: { ...details, responsibility_confirmed: details.responsibility_confirmed ?? false, upload_id: start.upload_id, filename: file.name },
    }),
  );
}
````

Diff for `frontend/src/pages/listings/upload.ts`:

````diff
diff --git a/frontend/src/pages/listings/upload.ts b/frontend/src/pages/listings/upload.ts
index 4526eaf..77f54f7 100644
--- a/frontend/src/pages/listings/upload.ts
+++ b/frontend/src/pages/listings/upload.ts
@@ -10,11 +10,13 @@ export class UploadError extends Error {
 }
 
 export const s3Upload = {
-  post(upload: PresignedPostOut, file: File, onProgress: (percent: number) => void): Promise<void> {
+  /** `sendContentType: false` for policies without a Content-Type condition (agreement documents,
+   * whose real format the API sniffs): S3 refuses form fields the policy does not name. */
+  post(upload: PresignedPostOut, file: File, onProgress: (percent: number) => void, { sendContentType = true } = {}): Promise<void> {
     return new Promise((resolve, reject) => {
       const form = new FormData();
       for (const [name, value] of Object.entries(upload.fields)) form.append(name, value);
-      if (!Object.keys(upload.fields).some((k) => k.toLowerCase() === "content-type")) form.append("Content-Type", file.type);
+      if (sendContentType && !Object.keys(upload.fields).some((k) => k.toLowerCase() === "content-type")) form.append("Content-Type", file.type);
       form.append("file", file); // S3 ignores every field after the file, so it goes last
       const xhr = new XMLHttpRequest();
       xhr.open("POST", upload.url);
````

Diff for `frontend/src/pages/tenancies/DraftManagement.tsx`:

````diff
diff --git a/frontend/src/pages/tenancies/DraftManagement.tsx b/frontend/src/pages/tenancies/DraftManagement.tsx
index eb73c0e..3a83ef5 100644
--- a/frontend/src/pages/tenancies/DraftManagement.tsx
+++ b/frontend/src/pages/tenancies/DraftManagement.tsx
@@ -130,8 +130,11 @@ function TenantsEditCard({ tenancy, rows, setRows }: { tenancy: TenancyOut; rows
   );
 }
 
+export const AGREEMENT_FIRST = "The tenancy agreement must be completed before the tenancy can start.";
+
 function ActivateCard({ tenancy, dirty, onDiscard }: { tenancy: TenancyOut; dirty: boolean; onDiscard: () => void }) {
   const toast = useToast();
+  const agreementDone = tenancy.agreement_status === "completed";
   const refresh = useRefresh(tenancy);
   const [confirming, setConfirming] = useState(false);
   const activate = useMutation({
@@ -150,13 +153,14 @@ function ActivateCard({ tenancy, dirty, onDiscard }: { tenancy: TenancyOut; dirt
   return (
     <Card title="Start the tenancy">
       <p className="text-sm text-body">Activate when the tenancy is agreed. Activating uses the saved terms and tenants.</p>
+      {!agreementDone && <p className="mt-2 text-sm font-semibold text-navy">{AGREEMENT_FIRST}</p>}
       {dirty && (
         <p className="mt-2 text-sm font-semibold text-red-700">
           Save or discard your changes first.{" "}
           <button type="button" className="underline" onClick={onDiscard}>Discard changes</button>
         </p>
       )}
-      <Button className="mt-3 w-full md:w-auto" disabled={dirty} onClick={() => setConfirming(true)}>Activate tenancy</Button>
+      <Button className="mt-3 w-full md:w-auto" disabled={dirty || !agreementDone} onClick={() => setConfirming(true)}>Activate tenancy</Button>
       <Dialog
         open={confirming}
         title="Activate this tenancy?"
@@ -186,6 +190,8 @@ function ActivateCard({ tenancy, dirty, onDiscard }: { tenancy: TenancyOut; dirt
 }
 
 function DeleteCard({ tenancy }: { tenancy: TenancyOut }) {
+  // An agreement with any upload makes the draft cancelled (kept for the record), not deleted.
+  const keeps = tenancy.agreement_status !== null && tenancy.agreement_status !== "awaiting_agency_upload";
   const toast = useToast();
   const navigate = useNavigate();
   const queryClient = useQueryClient();
@@ -194,7 +200,7 @@ function DeleteCard({ tenancy }: { tenancy: TenancyOut }) {
     mutationFn: async () =>
       unwrap(await api.DELETE("/api/v1/tenancies/{tenancy_id}", { params: { path: { tenancy_id: tenancy.id } } })),
     onSuccess: async () => {
-      toast.show("Draft tenancy deleted");
+      toast.show(keeps ? "Draft tenancy cancelled" : "Draft tenancy deleted");
       navigate(`/properties/${tenancy.property_id}`);
       queryClient.removeQueries({ queryKey: ["tenancy", tenancy.id] });
       void queryClient.invalidateQueries({ queryKey: ["tenancies"] });
@@ -206,21 +212,29 @@ function DeleteCard({ tenancy }: { tenancy: TenancyOut }) {
     setConfirming(false);
   };
   return (
-    <Card title="Delete the draft">
-      <p className="text-sm text-body">Not going ahead? Deleting a draft removes it completely. This can't be undone.</p>
-      <Button variant="destructive" className="mt-3 w-full md:w-auto" onClick={() => setConfirming(true)}>Delete draft</Button>
+    <Card title={keeps ? "Cancel the draft" : "Delete the draft"}>
+      <p className="text-sm text-body">
+        {keeps
+          ? "Not going ahead? The agreement has uploads, so the draft is cancelled and kept for the record. This can't be undone."
+          : "Not going ahead? Deleting a draft removes it completely. This can't be undone."}
+      </p>
+      <Button variant="destructive" className="mt-3 w-full md:w-auto" onClick={() => setConfirming(true)}>{keeps ? "Cancel draft" : "Delete draft"}</Button>
       <Dialog
         open={confirming}
-        title="Delete this draft tenancy?"
+        title={keeps ? "Cancel this draft tenancy?" : "Delete this draft tenancy?"}
         onClose={close}
         actions={
           <>
             <Button variant="secondary" onClick={close}>Cancel</Button>
-            <Button variant="destructive" loading={remove.isPending} onClick={() => remove.mutate()}>Delete draft</Button>
+            <Button variant="destructive" loading={remove.isPending} onClick={() => remove.mutate()}>{keeps ? "Cancel draft" : "Delete draft"}</Button>
           </>
         }
       >
-        <p>The draft and its tenant list are removed. Nothing has been shared with the tenants.</p>
+        <p>
+          {keeps
+            ? "The draft and its agreement are cancelled. Every file stays in the history."
+            : "The draft and its tenant list are removed. Nothing has been shared with the tenants."}
+        </p>
         {remove.error != null && (
           <p role="alert" className="mt-3 rounded-xl bg-red-50 px-3 py-2 font-medium text-red-700">
             {errorText(remove.error, "Could not delete the draft tenancy")}
````

Diff for `frontend/src/pages/tenancies/TenanciesCard.tsx`:

````diff
diff --git a/frontend/src/pages/tenancies/TenanciesCard.tsx b/frontend/src/pages/tenancies/TenanciesCard.tsx
index 56ef72a..f385e1f 100644
--- a/frontend/src/pages/tenancies/TenanciesCard.tsx
+++ b/frontend/src/pages/tenancies/TenanciesCard.tsx
@@ -6,7 +6,8 @@ import { useAuth } from "@/auth/AuthProvider";
 import { useCursorList } from "@/lib/useCursorList";
 import { errorText } from "@/api/errors";
 import { formatDate, formatRent } from "@/lib/format";
-import { Button, Card, StatusBadge } from "@/ui";
+import { Badge, Button, Card, StatusBadge } from "@/ui";
+import { agreementStatus } from "../agreements/labels";
 import { termText } from "./queries";
 
 type PropertyOut = components["schemas"]["PropertyOut"];
@@ -35,13 +36,18 @@ export function TenanciesCard({ property }: { property: PropertyOut }) {
                   <span className="block truncate text-sm font-semibold text-navy">{t.lead_tenant_name ?? "No lead tenant yet"}</span>
                   <span className="block text-xs text-body">{termText(t, formatDate)}</span>
                   <span className="block text-xs text-body">{formatRent(t.rent_pence, t.rent_frequency)}</span>
+                  {t.status === "draft" && t.agreement_status && (
+                    <span className="mt-1 block">
+                      <Badge tone={agreementStatus(t.agreement_status, "staff")[1]}>Agreement: {agreementStatus(t.agreement_status, "staff")[0]}</Badge>
+                    </span>
+                  )}
                 </span>
                 <StatusBadge status={t.status} />
               </>
             );
             return (
               <li key={t.id}>
-                {canManage ? (
+                {canManage || can("agreements.approve") ? (
                   <Link to={`/tenancies/${t.id}`} className="flex items-center gap-3 py-2.5 hover:bg-surface">{body}</Link>
                 ) : (
                   <div className="flex items-center gap-3 py-2.5">{body}</div>
````

Diff for `frontend/src/pages/tenancies/TenancyDetail.tsx`:

````diff
diff --git a/frontend/src/pages/tenancies/TenancyDetail.tsx b/frontend/src/pages/tenancies/TenancyDetail.tsx
index cdc20ec..dc254cf 100644
--- a/frontend/src/pages/tenancies/TenancyDetail.tsx
+++ b/frontend/src/pages/tenancies/TenancyDetail.tsx
@@ -5,6 +5,7 @@ import { formatDate, formatRent } from "@/lib/format";
 import { roleGroup } from "@/layout/nav";
 import { END_REASON_LABELS, JURISDICTION_LABELS, label } from "@/lib/labels";
 import { Badge, Card, KeyValue, LoadError, PageHeader, Spinner, StatusBadge } from "@/ui";
+import { AgreementCard } from "../agreements/AgreementCard";
 import { Forbidden } from "../Forbidden";
 import { ActiveManagement } from "./ActiveManagement";
 import { DraftManagement } from "./DraftManagement";
@@ -45,6 +46,7 @@ function TenantsCard({ tenancy }: { tenancy: TenancyOut }) {
 }
 
 function TenancyDetailBody({ tenancyId }: { tenancyId: string }) {
+  const { can } = useAuth();
   const query = useTenancyQuery(tenancyId);
   if (query.isPending) return <Spinner />;
   if (query.isError) return <LoadError error={query.error} thing="tenancy" />;
@@ -71,6 +73,7 @@ function TenancyDetailBody({ tenancyId }: { tenancyId: string }) {
         </Card>
         <TenantsCard tenancy={t} />
       </div>
+      {t.agreement_status && can("agreements.view") && <AgreementCard tenancyId={t.id} />}
       {t.can_manage && t.status === "draft" && <DraftManagement key={`${t.id}-draft`} tenancy={t} />}
       {t.can_manage && t.status === "active" && <ActiveManagement key={`${t.id}-active`} tenancy={t} />}
     </div>
````

Diff for `frontend/src/test/fixtures.ts`:

````diff
diff --git a/frontend/src/test/fixtures.ts b/frontend/src/test/fixtures.ts
index e155922..0a0c60a 100644
--- a/frontend/src/test/fixtures.ts
+++ b/frontend/src/test/fixtures.ts
@@ -5,6 +5,7 @@ export type Schemas = components["schemas"];
 export type Role = "agency_admin" | "agency_staff" | "landlord" | "tenant" | "applicant" | "owner_landlord";
 
 const AGENCY_PERMS = [
+  "agreements.manage", "agreements.view",
   "applications.decide", "applications.review", "applications.view", "listings.manage", "people.view",
   "profile.view", "properties.manage", "properties.view", "staff.view", "tenancies.manage", "tenancies.view",
   "viewings.manage", "viewings.view",
@@ -16,15 +17,16 @@ const OWNER_EXCLUDED = new Set(["staff.view", "staff.invite", "staff.remove", "p
 const PERMS: Record<Role, string[]> = {
   agency_admin: ADMIN_PERMS,
   // Overview contract (S-B1): agency_admin's grants minus the staff and approval keys, plus workspace.manage.
-  owner_landlord: [...ADMIN_PERMS.filter((p) => !OWNER_EXCLUDED.has(p)), "workspace.manage"].sort(),
+  owner_landlord: [...ADMIN_PERMS.filter((p) => !OWNER_EXCLUDED.has(p)), "agreements.sign", "workspace.manage"].sort(),
   agency_staff: AGENCY_PERMS,
   // listings.manage_own and properties.manage_own: migration 0012 (agency landlords only).
   landlord: [
+    "agreements.approve", "agreements.sign", "agreements.view",
     "applications.decide", "applications.view", "listings.manage_own", "profile.view", "properties.manage_own",
     "properties.set_approval", "properties.view", "tenancies.view", "viewings.view",
   ],
-  tenant: ["profile.view", "tenancies.view"],
-  applicant: ["applications.apply", "applications.view", "profile.view", "viewings.request", "viewings.view"],
+  tenant: ["agreements.sign", "agreements.view", "profile.view", "tenancies.view"],
+  applicant: ["agreements.sign", "agreements.view", "applications.apply", "applications.view", "profile.view", "viewings.request", "viewings.view"],
 };
 
 export function meFixture(role: Role, overrides: Partial<Me> = {}): Me {
@@ -174,6 +176,8 @@ export function tenancyFixture(overrides: Partial<Schemas["TenancyOut"]> = {}):
     landlord_names: ["James Anderson"],
     agency_name: "Prime Property Management",
     can_manage: true,
+    agreement_status: "completed",
+    cancelled_at: null,
     ...overrides,
   };
 }
@@ -189,6 +193,7 @@ export const TENANCY_LIST: Schemas["TenancyListItem"][] = [
     rent_pence: 185000,
     rent_frequency: "monthly",
     lead_tenant_name: "Sarah Williams",
+    agreement_status: "completed",
   },
 ];
 
@@ -424,6 +429,7 @@ export function personFixture(overrides: Partial<Schemas["PersonOut"]> = {}): Sc
     can_erase: true,
     erase_blockers: [],
     erase_confirm_with: "full_name",
+    erase_notice: null,
     ...overrides,
   };
 }
@@ -510,3 +516,96 @@ export function viewingFixture(overrides: Partial<Schemas["ViewingOut"]> = {}):
     ...overrides,
   };
 }
+
+// ---- Agreements (sub-project 4) ----
+export function agreementFileFixture(overrides: Partial<Schemas["AgreementFileOut"]> = {}): Schemas["AgreementFileOut"] {
+  return {
+    id: "f-v1",
+    kind: "unsigned",
+    version_no: 1,
+    version_label: "v1",
+    display_filename: "AST 2027.pdf",
+    content_type: "application/pdf",
+    size_bytes: 250_000,
+    scan_status: "clean",
+    created_at: "2026-12-14T09:00:00Z",
+    uploaded_by_name: "Emma Carter",
+    signer_id: null,
+    on_behalf: false,
+    on_behalf_reason: null,
+    signed_against_file_id: null,
+    is_current: true,
+    purged: false,
+    can_download: true,
+    ...overrides,
+  };
+}
+
+export function agreementSignerFixture(overrides: Partial<Schemas["AgreementSignerOut"]> = {}): Schemas["AgreementSignerOut"] {
+  return {
+    id: "s-sarah",
+    party: "tenant",
+    name: "Sarah Williams",
+    has_account: true,
+    is_me: false,
+    status: "awaiting",
+    correction_reason: null,
+    current_file_id: null,
+    accepted_at: null,
+    can_upload: false,
+    can_accept: false,
+    can_request_correction: false,
+    ...overrides,
+  };
+}
+
+export function agreementFixture(overrides: Partial<Schemas["AgreementOut"]> = {}): Schemas["AgreementOut"] {
+  return {
+    id: "ag-1",
+    tenancy_id: "t-riverside",
+    property_id: "p-riverside",
+    property_address: "24 Riverside Apartments, London E14 2AB",
+    tenancy_status: "draft",
+    status: "awaiting_agency_upload",
+    title: null,
+    document_type: null,
+    jurisdiction: "england",
+    signing_deadline: null,
+    landlord_approval_required: false,
+    landlord_approved_at: null,
+    waiting_for_landlord: false,
+    released_at: null,
+    completed_at: null,
+    executed_file_id: null,
+    cancelled_at: null,
+    cancel_reason: null,
+    files_purged: false,
+    created_at: "2026-12-14T08:00:00Z",
+    signers: [],
+    files: [],
+    can_upload_unsigned: false,
+    can_approve: false,
+    can_release: false,
+    can_start_review: false,
+    can_complete: false,
+    can_cancel: false,
+    landlord_choices: [],
+    ...overrides,
+  };
+}
+
+export function agreementListItem(overrides: Partial<Schemas["AgreementListItem"]> = {}): Schemas["AgreementListItem"] {
+  return {
+    id: "ag-1",
+    tenancy_id: "t-riverside",
+    property_id: "p-riverside",
+    property_address: "24 Riverside Apartments, London E14 2AB",
+    status: "awaiting_agency_upload",
+    title: null,
+    signing_deadline: null,
+    waiting_for_landlord: false,
+    action_needed: false,
+    updated_at: "2026-12-14T09:00:00Z",
+    ...overrides,
+  };
+}
````

Diff for `frontend/src/test/handlers.ts`:

````diff
diff --git a/frontend/src/test/handlers.ts b/frontend/src/test/handlers.ts
index 9ff186a..c11497e 100644
--- a/frontend/src/test/handlers.ts
+++ b/frontend/src/test/handlers.ts
@@ -10,6 +10,23 @@ export const handlers = [
   // Viewings (5b): the agency sidebar badge and the property card ask on every agency screen.
   http.get("*/api/v1/viewings", () => HttpResponse.json({ items: [], next_cursor: null })),
   http.get("*/api/v1/viewings/summary", () => HttpResponse.json({ awaiting_time: 0, outcome_needed: 0 })),
+  // Agreements (sub-project 4): Home asks for the action-needed list and, for managers, the counts;
+  // a tenancy without an agreement answers 404, which hides the agreement card.
+  http.get("*/api/v1/agreements", () => HttpResponse.json({ items: [], next_cursor: null })),
+  http.get("*/api/v1/agreements/summary", () =>
+    HttpResponse.json({
+      awaiting_upload: 0,
+      awaiting_approval: 0,
+      ready_to_release: 0,
+      awaiting_signature: 0,
+      ready_for_review: 0,
+      under_review: 0,
+      awaiting_other_signature: 0,
+    }),
+  ),
+  http.get("*/api/v1/tenancies/:tenancyId/agreement", () =>
+    HttpResponse.json({ type: "not-found", title: "Not found", status: 404 }, { status: 404 }),
+  ),
   // S-F3: landlords' property pages ask who can access the property; 404 means the card stays hidden.
   http.get("*/api/v1/properties/:propertyId/access", () =>
     HttpResponse.json({ type: "not-found", title: "Not found", status: 404 }, { status: 404 }),
````

Diff for `frontend/src/ui/StatusBadge.tsx`:

````diff
diff --git a/frontend/src/ui/StatusBadge.tsx b/frontend/src/ui/StatusBadge.tsx
index 3bc5442..44ae29c 100644
--- a/frontend/src/ui/StatusBadge.tsx
+++ b/frontend/src/ui/StatusBadge.tsx
@@ -9,6 +9,7 @@ const STAFF: Record<string, [string, BadgeTone]> = {
   draft: ["Draft", "gray"],
   active: ["Active", "green"],
   ended: ["Ended", "gray"],
+  cancelled: ["Cancelled", "gray"],
   published: ["Published", "green"],
   closed: ["Closed", "gray"],
   submitted: ["Awaiting review", "amber"],
````

- [ ] **Step 4: Run the tests and the gate**

```bash
export PATH="$HOME/.nvm/versions/node/v20.11.1/bin:$PATH" && cd frontend && npm run lint && npm run typecheck && npm test
```

Expected: lint and type-check clean; all frontend tests pass.

- [ ] **Step 5: Commit**

```bash
git add frontend/src/pages/agreements/ActionDialogs.tsx frontend/src/pages/agreements/AgreementCard.tsx frontend/src/pages/agreements/UploadDialog.tsx frontend/src/pages/agreements/agreement-card.test.tsx frontend/src/pages/agreements/labels.ts frontend/src/pages/agreements/queries.ts frontend/src/pages/agreements/upload.ts frontend/src/pages/listings/upload.test.ts frontend/src/pages/listings/upload.ts frontend/src/pages/tenancies/DraftManagement.tsx frontend/src/pages/tenancies/TenanciesCard.tsx frontend/src/pages/tenancies/TenancyDetail.tsx frontend/src/pages/tenancies/tenancies.test.tsx frontend/src/test/fixtures.ts frontend/src/test/handlers.ts frontend/src/ui/StatusBadge.tsx
git commit -m "feat(app): agreement card on the tenancy page with upload, release, review and completion" --trailer "Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>" --trailer "Claude-Session: https://claude.ai/code/session_01D7GexYvpmShBi1HqMicQ24"
```


### Task F-2: Your agreement, the Agreements list, action-needed cards and the erasure notice

The rest of spec section 10. `/agreements` (until now "Coming soon") is the agency's list with the dashboard counts and a status filter, a landlord's list of their properties' agreements, and for tenants and applicants one "Your agreement" section per agreement: what to do now, download, upload the signed copy with progress and receipt, plain status, correction reason and the executed copy. Home shows the "Action needed" card and, for managers, the counts. My tenancy shows Your agreement. Applicants get an "Agreement" menu entry (plan-writer note 3), owners an "Agreements" one. The person page explains the new blocker and the retention notice.

**Files:**

- Modify: `frontend/src/layout/layout.test.tsx`
- Modify: `frontend/src/layout/nav.ts`
- Modify: `frontend/src/pages/Home.tsx`
- Create: `frontend/src/pages/agreements/AgreementsPage.tsx`
- Create: `frontend/src/pages/agreements/YourAgreement.tsx`
- Create: `frontend/src/pages/agreements/agreements-page.test.tsx`
- Modify: `frontend/src/pages/owner.test.tsx`
- Modify: `frontend/src/pages/people/PersonPage.tsx`
- Modify: `frontend/src/pages/people/people.test.tsx`
- Modify: `frontend/src/pages/tenancies/MyTenancy.tsx`
- Modify: `frontend/src/pages/tenancies/my-tenancy.test.tsx`
- Modify: `frontend/src/routes.tsx`

**Interfaces:**

- `AgreementsPage`, `AgreementSummaryCard`, `ActionNeededCard`, `useAgreementSummary`; `YourAgreement({ tenancyId, title? })`, `nextStep(agreement)`.
- Route `/agreements` (`agreements.view`); `COMING_SOON_ROUTES` loses `/agreements`.

- [ ] **Step 1: Write the tests**

Diff for `frontend/src/layout/layout.test.tsx`:

````diff
diff --git a/frontend/src/layout/layout.test.tsx b/frontend/src/layout/layout.test.tsx
index 52851c5..714da56 100644
--- a/frontend/src/layout/layout.test.tsx
+++ b/frontend/src/layout/layout.test.tsx
@@ -56,9 +56,9 @@ test("applicants get their own navigation and land on My applications", async ()
   renderWithProviders(<AppRoutes />, { route: "/" });
   expect(await screen.findByRole("heading", { name: "My applications" })).toBeInTheDocument();
   const main = screen.getByRole("navigation", { name: "Main" });
-  expect(within(main).getAllByRole("link").map((a) => a.textContent)).toEqual(["My applications", "My viewings", "Profile"]);
+  expect(within(main).getAllByRole("link").map((a) => a.textContent)).toEqual(["My applications", "My viewings", "Agreement", "Profile"]);
   const tabs = screen.getByRole("navigation", { name: "Tabs" });
-  expect(within(tabs).getAllByRole("link").map((a) => a.textContent)).toEqual(["My applications", "My viewings", "Profile"]);
+  expect(within(tabs).getAllByRole("link").map((a) => a.textContent)).toEqual(["My applications", "My viewings", "Agreement", "Profile"]);
 });
 
 test("other roles still land on home", async () => {
````

New file `frontend/src/pages/agreements/agreements-page.test.tsx`:

````tsx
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
````

Diff for `frontend/src/pages/owner.test.tsx`:

````diff
diff --git a/frontend/src/pages/owner.test.tsx b/frontend/src/pages/owner.test.tsx
index 69e89b7..1ce484b 100644
--- a/frontend/src/pages/owner.test.tsx
+++ b/frontend/src/pages/owner.test.tsx
@@ -33,7 +33,7 @@ test("owners get their own navigation, without Team", async () => {
   expect(await screen.findByRole("heading", { level: 1, name: /Emma/ })).toBeInTheDocument();
   const main = screen.getByRole("navigation", { name: "Main" });
   expect(within(main).getAllByRole("link").map((a) => a.textContent)).toEqual([
-    "Dashboard", "Properties", "Listings", "Applications", "Viewings", "Tenancies", "People", "Profile",
+    "Dashboard", "Properties", "Listings", "Applications", "Viewings", "Tenancies", "Agreements", "People", "Profile",
   ]);
   const tabs = screen.getByRole("navigation", { name: "Tabs" });
   expect(within(tabs).getAllByRole("link").map((a) => a.textContent)).toEqual(["Home", "Properties", "Applications", "Tenancies", "Profile"]);
````

Diff for `frontend/src/pages/people/people.test.tsx`:

````diff
diff --git a/frontend/src/pages/people/people.test.tsx b/frontend/src/pages/people/people.test.tsx
index 82f0a6f..0e8ac7c 100644
--- a/frontend/src/pages/people/people.test.tsx
+++ b/frontend/src/pages/people/people.test.tsx
@@ -183,3 +183,22 @@ test("cancel closes the dialog and sends nothing", async () => {
   expect(screen.queryByRole("dialog")).toBeNull();
   expect(posted).toBe(false);
 });
+
+test("an agreement in progress blocks erasure and a kept agreement is explained", async () => {
+  setup(
+    "agency_admin",
+    personFixture({
+      can_erase: false,
+      erase_blockers: ["open_agreement"],
+      erase_notice: "A signed agreement must be kept until 1 March 2032",
+    }),
+  );
+  renderWithProviders(<AppRoutes />, { route: "/people/u-amelia" });
+  const section = await screen.findByRole("region", { name: "Personal data" });
+  expect(within(section).getByText("They are signing a tenancy agreement that is still in progress.")).toBeInTheDocument();
+  expect(
+    within(section).getByText(
+      "A signed agreement must be kept until 1 March 2032. Their other personal data can still be erased; the signed agreement is not changed.",
+    ),
+  ).toBeInTheDocument();
+});
````

Diff for `frontend/src/pages/tenancies/my-tenancy.test.tsx`:

````diff
diff --git a/frontend/src/pages/tenancies/my-tenancy.test.tsx b/frontend/src/pages/tenancies/my-tenancy.test.tsx
index 70ff396..393d9ea 100644
--- a/frontend/src/pages/tenancies/my-tenancy.test.tsx
+++ b/frontend/src/pages/tenancies/my-tenancy.test.tsx
@@ -2,7 +2,7 @@ import { screen, within } from "@testing-library/react";
 import userEvent from "@testing-library/user-event";
 import { http, HttpResponse } from "msw";
 import { AppRoutes } from "@/routes";
-import { meFixture, TENANCY_LIST, tenancyFixture } from "@/test/fixtures";
+import { agreementFileFixture, agreementFixture, meFixture, TENANCY_LIST, tenancyFixture } from "@/test/fixtures";
 import { renderWithProviders } from "@/test/render";
 import { server } from "@/test/server";
 
@@ -12,7 +12,13 @@ function asTenant() {
 
 test("tenant sees the prototype My tenancy page", async () => {
   asTenant();
+  const executed = agreementFileFixture({ id: "f-exec", kind: "executed", display_filename: "Signed AST.pdf", is_current: false });
   server.use(
+    http.get("*/api/v1/tenancies/t-riverside/agreement", () =>
+      HttpResponse.json(
+        agreementFixture({ status: "completed", tenancy_status: "active", title: "Assured shorthold tenancy", files: [executed], executed_file_id: "f-exec" }),
+      ),
+    ),
     http.get("*/api/v1/tenancies", ({ request }) => {
       expect(new URL(request.url).searchParams.get("status")).toBe("active");
       return HttpResponse.json({ items: TENANCY_LIST, next_cursor: null });
@@ -27,8 +33,9 @@ test("tenant sees the prototype My tenancy page", async () => {
   expect(within(details).getByText("£1,850")).toBeInTheDocument();
   expect(within(details).getByText("England")).toBeInTheDocument();
   expect(within(details).getByText("30 days")).toBeInTheDocument();
-  const docs = screen.getByRole("region", { name: "Agreement documents" });
-  expect(within(docs).getByText("Coming soon")).toBeInTheDocument();
+  const docs = screen.getByRole("region", { name: "Your agreement" });
+  expect(await within(docs).findByText("Your agreement is complete. You can download the final signed copy.")).toBeInTheDocument();
+  expect(within(docs).getByRole("button", { name: "Download the final signed agreement" })).toBeInTheDocument();
   const property = screen.getByRole("region", { name: "Property information" });
   expect(within(property).getByText("24 Riverside Apartments, London E14 2AB")).toBeInTheDocument();
   expect(within(property).getByText("Flat")).toBeInTheDocument();
````

- [ ] **Step 2: Run them and see them fail**

```bash
export PATH="$HOME/.nvm/versions/node/v20.11.1/bin:$PATH" && cd frontend && npx vitest run src/pages/agreements src/layout src/pages/owner.test.tsx src/pages/tenancies/my-tenancy.test.tsx src/pages/people
```

Expected: `agreements-page.test.tsx` lands on "Coming soon"; the navigation and My tenancy tests fail on the new entries and the Your agreement section.

- [ ] **Step 3: Implement**

Diff for `frontend/src/layout/nav.ts`:

````diff
diff --git a/frontend/src/layout/nav.ts b/frontend/src/layout/nav.ts
index c1fd2a3..56ffa35 100644
--- a/frontend/src/layout/nav.ts
+++ b/frontend/src/layout/nav.ts
@@ -62,6 +62,7 @@ export const MOBILE_TABS: Record<RoleGroup, NavItem[]> = {
   applicant: [
     { label: "My applications", to: "/my-applications", icon: "file" },
     { label: "My viewings", to: "/my-viewings", icon: "clip" },
+    { label: "Agreement", to: "/agreements", icon: "receipt" },
     { label: "Profile", to: "/profile", icon: "user" },
   ],
 };
@@ -90,6 +91,7 @@ export const SIDEBAR: Record<RoleGroup, NavItem[]> = {
     { label: "Applications", to: "/applications", icon: "users" },
     { label: "Viewings", to: "/viewings", icon: "clip", permission: "viewings.manage", badge: "viewings" },
     { label: "Tenancies", to: "/tenancies", icon: "file" },
+    { label: "Agreements", to: "/agreements", icon: "receipt" },
     { label: "People", to: "/people", icon: "team" },
     { label: "Profile", to: "/profile", icon: "user" },
   ],
@@ -119,6 +121,8 @@ export const SIDEBAR: Record<RoleGroup, NavItem[]> = {
   applicant: [
     { label: "My applications", to: "/my-applications", icon: "file" },
     { label: "My viewings", to: "/my-viewings", icon: "clip" },
+    // A tenancy's people are still applicants while they sign: the tenant role comes with activation.
+    { label: "Agreement", to: "/agreements", icon: "receipt" },
     { label: "Profile", to: "/profile", icon: "user" },
   ],
 };
@@ -130,7 +134,6 @@ export const OPERATOR_SIDEBAR: NavItem[] = [
 ];
 
 export const COMING_SOON_ROUTES = [
-  { path: "/agreements", title: "Agreements" },
   { path: "/finance", title: "Finance" },
   { path: "/inspections", title: "Inspections" },
   { path: "/issues", title: "Issues and complaints" },
````

Diff for `frontend/src/pages/Home.tsx`:

````diff
diff --git a/frontend/src/pages/Home.tsx b/frontend/src/pages/Home.tsx
index 0a37505..d425375 100644
--- a/frontend/src/pages/Home.tsx
+++ b/frontend/src/pages/Home.tsx
@@ -5,6 +5,7 @@ import { ApiError, unwrap } from "@/api/errors";
 import { useAuth } from "@/auth/AuthProvider";
 import { useSelfManaged } from "@/auth/workspace";
 import { ROLE_LABELS } from "@/layout/nav";
+import { ActionNeededCard, AgreementSummaryCard } from "@/pages/agreements/AgreementsPage";
 import { Button, Card, Hero, useToast } from "@/ui";
 
 function greeting(date = new Date()): string {
@@ -43,7 +44,7 @@ function NewAccessNotice() {
 }
 
 export function Home() {
-  const { me, activeMembership } = useAuth();
+  const { me, activeMembership, can } = useAuth();
   const selfManaged = useSelfManaged();
   const firstName = me?.user.full_name.split(" ")[0] || "there";
   return (
@@ -53,6 +54,8 @@ export function Home() {
         <p className="text-sm text-body">{activeMembership?.agency_name}</p>
       </div>
       <NewAccessNotice />
+      <ActionNeededCard />
+      {can("agreements.manage") && <AgreementSummaryCard />}
       <Hero title="Your dashboard is on its way" subtitle="Properties, agreements, rent and issues arrive in the next releases." />
       <Card title="What you can do now">
         <p className="text-sm text-body">
````

New file `frontend/src/pages/agreements/AgreementsPage.tsx`:

````tsx
import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { api } from "@/api/client";
import type { components } from "@/api/schema";
import { errorText, unwrap } from "@/api/errors";
import { useAuth } from "@/auth/AuthProvider";
import { roleGroup } from "@/layout/nav";
import { formatDate } from "@/lib/format";
import { useCursorList } from "@/lib/useCursorList";
import { Badge, Button, Card, EmptyState, LinkRow, PageHeader, SelectField, Spinner } from "@/ui";
import { Forbidden } from "../Forbidden";
import { agreementStatus } from "./labels";
import { YourAgreement } from "./YourAgreement";

type AgreementListItem = components["schemas"]["AgreementListItem"];
type Summary = components["schemas"]["AgreementSummaryOut"];

const SUMMARY: [keyof Summary, string][] = [
  ["awaiting_upload", "Awaiting upload"],
  ["awaiting_approval", "Awaiting landlord approval"],
  ["ready_to_release", "Ready to send"],
  ["awaiting_signature", "Awaiting tenant signature"],
  ["ready_for_review", "Signed copies to review"],
  ["under_review", "Under review"],
  ["awaiting_other_signature", "Awaiting other signatures"],
];

export function useAgreementSummary(enabled: boolean) {
  return useQuery({
    queryKey: ["agreements", "summary"],
    enabled,
    queryFn: async () => unwrap(await api.GET("/api/v1/agreements/summary")),
  });
}

/** Agency dashboard counts (spec section 10). */
export function AgreementSummaryCard() {
  const summary = useAgreementSummary(true);
  if (summary.isPending || summary.isError) return null;
  return (
    <Card title="Agreements">
      <dl className="grid grid-cols-2 gap-3 md:grid-cols-4">
        {SUMMARY.map(([key, text]) => (
          <div key={key} className="rounded-xl bg-surface px-3 py-2">
            <dt className="text-xs text-body">{text}</dt>
            <dd className="text-lg font-bold text-navy">{summary.data[key]}</dd>
          </div>
        ))}
      </dl>
    </Card>
  );
}

function rowLines(a: AgreementListItem): string[] {
  return [a.title ?? "No agreement uploaded yet", a.signing_deadline ? `Sign by ${formatDate(a.signing_deadline)}` : ""].filter(Boolean);
}

function StaffList() {
  const { can } = useAuth();
  const [status, setStatus] = useState("");
  const list = useCursorList<AgreementListItem>(["agreements", { status }], async (cursor) =>
    unwrap(
      await api.GET("/api/v1/agreements", {
        params: { query: { cursor: cursor ?? undefined, limit: 25, status: (status || undefined) as AgreementListItem["status"] | undefined, include_closed: status === "completed" || status === "cancelled" } },
      }),
    ),
  );
  const options = [{ value: "", label: "All in progress" }, ...SUMMARY_STATUSES.map(([value, text]) => ({ value, label: text }))];
  return (
    <div className="space-y-4">
      <PageHeader title="Agreements" />
      {can("agreements.manage") && <AgreementSummaryCard />}
      <SelectField label="Show" name="status" value={status} onChange={setStatus} options={options} />
      {list.isLoading ? (
        <Spinner />
      ) : list.error ? (
        <EmptyState title="Couldn't load the agreements" text={errorText(list.error, "Please try again.")} />
      ) : list.items.length === 0 ? (
        <EmptyState title="No agreements here" text="Each draft tenancy gets an agreement. Open a draft tenancy to upload one." />
      ) : (
        <Card>
          <div className="divide-y divide-surface">
            {list.items.map((a) => {
              const [text, tone] = agreementStatus(a.status, "staff", a.waiting_for_landlord);
              return (
                <LinkRow
                  key={a.id}
                  to={`/tenancies/${a.tenancy_id}`}
                  icon="file"
                  title={a.property_address}
                  lines={rowLines(a)}
                  badge={
                    <span className="flex gap-1">
                      <Badge tone={tone}>{text}</Badge>
                      {a.action_needed && <Badge tone="red">Action needed</Badge>}
                    </span>
                  }
                />
              );
            })}
          </div>
          {list.hasMore && <Button variant="secondary" className="mt-3 w-full" loading={list.isLoadingMore} onClick={list.loadMore}>Load more</Button>}
        </Card>
      )}
    </div>
  );
}

const SUMMARY_STATUSES: [string, string][] = [
  ["awaiting_agency_upload", "Awaiting agency upload"],
  ["agency_draft_uploaded", "Agency draft uploaded"],
  ["awaiting_tenant_signature", "Awaiting tenant signature"],
  ["signed_document_received", "Signed document received"],
  ["under_agency_review", "Under agency review"],
  ["correction_requested", "Correction requested"],
  ["awaiting_other_signature", "Awaiting other signature"],
  ["completed", "Completed"],
  ["cancelled", "Cancelled"],
];

/** Tenants and applicants: one "Your agreement" section per agreement they sign. */
function TenantAgreements() {
  const list = useQuery({
    queryKey: ["agreements", { mine: true }],
    queryFn: async () => unwrap(await api.GET("/api/v1/agreements", { params: { query: { include_closed: true, limit: 25 } } })).items,
  });
  return (
    <div className="space-y-4">
      <PageHeader title="Your agreement" />
      {list.isPending ? (
        <Spinner />
      ) : list.isError ? (
        <EmptyState title="Couldn't load your agreement" text={errorText(list.error, "Please try again.")} />
      ) : list.data.length === 0 ? (
        <EmptyState title="No agreement yet" text="When the agent or landlord sends you a tenancy agreement to sign, it appears here." />
      ) : (
        list.data.map((a) => <YourAgreement key={a.id} tenancyId={a.tenancy_id} title={a.property_address} />)
      )}
    </div>
  );
}

export function AgreementsPage() {
  const { can, role } = useAuth();
  if (!can("agreements.view")) return <Forbidden />;
  const group = roleGroup(role);
  return group === "tenant" || group === "applicant" ? <TenantAgreements /> : <StaffList />;
}

/** Home: the agreements waiting for the caller ("Action needed" cards, spec section 6). */
export function ActionNeededCard() {
  const { can } = useAuth();
  const list = useQuery({
    queryKey: ["agreements", { actionNeeded: true }],
    enabled: can("agreements.view"),
    queryFn: async () => unwrap(await api.GET("/api/v1/agreements", { params: { query: { limit: 50 } } })).items.filter((a) => a.action_needed),
  });
  if (!list.data || list.data.length === 0) return null;
  return (
    <section aria-label="Action needed" className="rounded-card border border-amber-200 bg-amber-50 p-4">
      <h2 className="text-base font-semibold text-navy">Action needed</h2>
      <div className="mt-1 divide-y divide-amber-100">
        {list.data.map((a) => (
          <LinkRow key={a.id} to={homeLink(a, can)} icon="file" title={a.property_address} lines={[actionText(a, can)]} />
        ))}
      </div>
    </section>
  );
}

function homeLink(a: AgreementListItem, can: (p: string) => boolean): string {
  return can("agreements.approve") || can("agreements.manage") ? `/tenancies/${a.tenancy_id}` : "/agreements";
}

function actionText(a: AgreementListItem, can: (p: string) => boolean): string {
  if (a.waiting_for_landlord && can("agreements.approve")) return "Approve the agreement";
  if (can("agreements.manage")) return agreementStatus(a.status, "staff", a.waiting_for_landlord)[0];
  return a.status === "correction_requested" ? "Your signed copy needs a correction" : "Sign and upload your agreement";
}
````

New file `frontend/src/pages/agreements/YourAgreement.tsx`:

````tsx
import { useState } from "react";
import { formatDate, formatDateTime } from "@/lib/format";
import { Badge, Button, Card, LoadError, Spinner } from "@/ui";
import { DownloadButton } from "./AgreementCard";
import { agreementStatus } from "./labels";
import { useTenancyAgreement, type AgreementOut } from "./queries";
import { UploadSignedDialog } from "./UploadDialog";

/** What the tenant should do now, in plain words (spec section 10). */
export function nextStep(a: AgreementOut): string {
  const me = a.signers.find((s) => s.is_me);
  if (a.status === "completed") return "Your agreement is complete. You can download the final signed copy.";
  if (a.status === "cancelled") return "This agreement was cancelled. The agent or landlord will tell you what happens next.";
  if (!me) return "The agent or landlord is preparing your agreement. We'll email you when it's ready to sign.";
  if (me.status === "correction_requested") return `Your signed copy needs a correction: ${me.correction_reason ?? ""}`.trim();
  if (me.status === "awaiting") return "Download the agreement, sign it the way the agent or landlord asked, then upload your signed copy.";
  if (me.status === "accepted") return "Your signed copy has been accepted. You'll be told when the agreement is complete.";
  return "We've received your signed copy. It is checked before the agreement is complete.";
}

function Body({ agreement }: { agreement: AgreementOut }) {
  const [uploading, setUploading] = useState(false);
  const me = agreement.signers.find((s) => s.is_me);
  const [text, tone] = agreementStatus(agreement.status, "tenant");
  const current = agreement.files.find((f) => f.is_current);
  const executed = agreement.files.find((f) => f.id === agreement.executed_file_id);
  const mine = agreement.files.filter((f) => f.kind === "signed").reverse();
  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center gap-2">
        <Badge tone={tone}>{text}</Badge>
        {agreement.title && <span className="text-sm font-semibold text-navy">{agreement.title}</span>}
      </div>
      <p className="text-sm text-body">{nextStep(agreement)}</p>
      {agreement.signing_deadline && agreement.status !== "completed" && <p className="text-xs text-body">Please sign by {formatDate(agreement.signing_deadline)}.</p>}
      <div className="flex flex-wrap gap-2">
        {executed && <DownloadButton agreement={agreement} file={executed} label="the final signed agreement" />}
        {!executed && current && (
          <div className="flex items-center gap-2">
            <span className="text-sm text-navy">Version {current.version_no}{current.version_label ? ` (${current.version_label})` : ""}</span>
            <DownloadButton agreement={agreement} file={current} label="the agreement" />
          </div>
        )}
        {me?.can_upload && <Button onClick={() => setUploading(true)}>Upload signed copy</Button>}
      </div>
      {mine.length > 0 && (
        <div>
          <h3 className="mb-1 text-sm font-semibold text-navy">Your uploads</h3>
          <ul className="space-y-1 text-xs text-body">
            {mine.map((f) => (
              <li key={f.id}>
                Received {formatDateTime(f.created_at)}: {f.display_filename}
                {f.scan_status === "infected" || f.scan_status === "failed" ? " (this file could not be accepted, please upload another)" : ""}
              </li>
            ))}
          </ul>
        </div>
      )}
      {uploading && me && <UploadSignedDialog agreement={agreement} signer={me} onClose={() => setUploading(false)} />}
    </div>
  );
}

export function YourAgreement({ tenancyId, title = "Your agreement" }: { tenancyId: string; title?: string }) {
  const query = useTenancyAgreement(tenancyId);
  return (
    <Card title={title}>
      {query.isPending ? <Spinner /> : query.isError ? <LoadError error={query.error} thing="agreement" /> : <Body agreement={query.data} />}
    </Card>
  );
}
````

Diff for `frontend/src/pages/people/PersonPage.tsx`:

````diff
diff --git a/frontend/src/pages/people/PersonPage.tsx b/frontend/src/pages/people/PersonPage.tsx
index 9d70322..ef38d3a 100644
--- a/frontend/src/pages/people/PersonPage.tsx
+++ b/frontend/src/pages/people/PersonPage.tsx
@@ -17,6 +17,7 @@ const BLOCKERS: Record<string, string> = {
   active_tenancy: "They have an active tenancy with your agency.",
   open_application: "They have an open application.",
   open_viewing: "They have an open viewing. Cancel it first.",
+  open_agreement: "They are signing a tenancy agreement that is still in progress.",
   other_agency: "They have access to another agency.",
   staff_member: "They are a member of agency staff.",
   already_erased: "Their personal data has already been erased.",
@@ -73,6 +74,11 @@ function PersonalDataCard({ person }: { person: PersonOut }) {
           </ul>
         </>
       )}
+      {person.erase_notice && (
+        <p className="mt-3 rounded-xl bg-surface px-3 py-2 text-sm text-navy">
+          {person.erase_notice}. Their other personal data can still be erased; the signed agreement is not changed.
+        </p>
+      )}
     </Card>
   );
 }
````

Diff for `frontend/src/pages/tenancies/MyTenancy.tsx`:

````diff
diff --git a/frontend/src/pages/tenancies/MyTenancy.tsx b/frontend/src/pages/tenancies/MyTenancy.tsx
index a4c52cf..df3739e 100644
--- a/frontend/src/pages/tenancies/MyTenancy.tsx
+++ b/frontend/src/pages/tenancies/MyTenancy.tsx
@@ -6,6 +6,7 @@ import { useAuth } from "@/auth/AuthProvider";
 import { formatDate, formatMoney } from "@/lib/format";
 import { JURISDICTION_LABELS, PROPERTY_TYPE_LABELS, label } from "@/lib/labels";
 import { Badge, Card, EmptyState, KeyValue, LoadError, PageHeader, SelectField, Spinner } from "@/ui";
+import { YourAgreement } from "../agreements/YourAgreement";
 import { Forbidden } from "../Forbidden";
 import { termText, useTenancyQuery } from "./queries";
 
@@ -68,15 +69,13 @@ function MyTenancyBody() {
               ]}
             />
           </Card>
-          <Card title="Agreement documents">
-            <div className="flex items-center gap-3">
-              <div className="min-w-0 flex-1">
-                <p className="text-sm font-semibold text-navy">Residential tenancy agreement</p>
-                <p className="text-xs text-body">Your signed agreement will appear here.</p>
-              </div>
-              <Badge tone="gray">Coming soon</Badge>
-            </div>
-          </Card>
+          {t.agreement_status ? (
+            <YourAgreement tenancyId={t.id} />
+          ) : (
+            <Card title="Your agreement">
+              <p className="text-sm text-body">This tenancy started before agreements were kept here. Ask your landlord or agency for a copy.</p>
+            </Card>
+          )}
           <Card title="Property information">
             <KeyValue
               rows={[
````

Diff for `frontend/src/routes.tsx`:

````diff
diff --git a/frontend/src/routes.tsx b/frontend/src/routes.tsx
index ec2c219..ffcfcab 100644
--- a/frontend/src/routes.tsx
+++ b/frontend/src/routes.tsx
@@ -2,6 +2,7 @@ import { Navigate, Route, Routes } from "react-router-dom";
 import { useAuth } from "@/auth/AuthProvider";
 import { ApplicationDetail } from "@/pages/applications/ApplicationDetail";
 import { ApplicationsList } from "@/pages/applications/ApplicationsList";
+import { AgreementsPage } from "@/pages/agreements/AgreementsPage";
 import { ApplyPage } from "@/pages/apply/ApplyPage";
 import { AccessChanged } from "@/pages/AccessChanged";
 import { AppLayout } from "@/layout/AppLayout";
@@ -116,6 +117,7 @@ function MainRoutes() {
         <Route path="/my-viewings" element={<MyViewings />} />
         <Route path="/viewings" element={<ViewingsList />} />
         <Route path="/viewings/:viewingId" element={<ViewingDetail />} />
+        <Route path="/agreements" element={<AgreementsPage />} />
         <Route path="/start-workspace" element={<StartWorkspace />} />
         {COMING_SOON_ROUTES.map((r) => (
           <Route key={r.path} path={r.path} element={<ComingSoon title={r.title} />} />
````

- [ ] **Step 4: Run the tests and the gate**

```bash
export PATH="$HOME/.nvm/versions/node/v20.11.1/bin:$PATH" && cd frontend && npm run lint && npm run typecheck && npm test && npm run build
```

Expected: lint and type-check clean; all frontend tests pass; the build succeeds.

- [ ] **Step 5: Commit**

```bash
git add frontend/src/layout/layout.test.tsx frontend/src/layout/nav.ts frontend/src/pages/Home.tsx frontend/src/pages/agreements/AgreementsPage.tsx frontend/src/pages/agreements/YourAgreement.tsx frontend/src/pages/agreements/agreements-page.test.tsx frontend/src/pages/owner.test.tsx frontend/src/pages/people/PersonPage.tsx frontend/src/pages/people/people.test.tsx frontend/src/pages/tenancies/MyTenancy.tsx frontend/src/pages/tenancies/my-tenancy.test.tsx frontend/src/routes.tsx
git commit -m "feat(app): Your agreement for tenants, the Agreements list, action-needed cards and the erasure notice" --trailer "Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>" --trailer "Claude-Session: https://claude.ai/code/session_01D7GexYvpmShBi1HqMicQ24"
```
