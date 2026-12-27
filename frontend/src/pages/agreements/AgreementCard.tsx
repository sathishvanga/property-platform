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
  const [text, tone] = agreementStatus(agreement.status, "staff", agreement.waiting_for_landlord, agreement.file_rejected, agreement.ready_to_release);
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
      {agreement.file_rejected && (
        <p className="text-sm font-semibold text-red-700">
          The security check rejected this file. {agreement.can_upload_unsigned ? "Upload a new version of the agreement." : "A new version needs to be uploaded."}
        </p>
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
