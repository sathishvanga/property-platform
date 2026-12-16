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
