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
