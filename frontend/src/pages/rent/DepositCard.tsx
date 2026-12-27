import { useMutation } from "@tanstack/react-query";
import { useRef, useState } from "react";
import { Link } from "react-router-dom";
import { api } from "@/api/client";
import { errorText, fieldErrors, unwrap } from "@/api/errors";
import { useSelfManaged } from "@/auth/workspace";
import { formatDate, formatMoney, penceToPounds, poundsToPence } from "@/lib/format";
import { Badge, Button, Card, DateField, Dialog, FormError, KeyValue, SelectField, Spinner, TAP_TARGET, TextArea, TextField, useToast } from "@/ui";
import { EvidenceUploader, readyIds, type Upload } from "../cases/EvidenceUploader";
import { FileGallery } from "../cases/FileGallery";
import {
  DEPOSIT_FILES_PER_BATCH,
  HELD_BY_LABELS,
  MAX_DEPOSIT_FILES,
  MAX_SCHEME_NAME,
  RECORD_ONLY,
  heldByOptions,
  useDeposit,
  useRefreshDeposit,
  type Deposit,
} from "./deposit";
import { AMOUNT_MESSAGE, MAX_AMOUNT_PENCE, MAX_NOTE, MAX_REFERENCE } from "./labels";

type Problems = Record<string, string | undefined>;

function rows(d: Deposit) {
  const protectedValue = d.protected_on ? (
    formatDate(d.protected_on)
  ) : d.unprotected_notice ? (
    <Badge tone="amber">Not recorded as protected</Badge>
  ) : (
    "Not recorded"
  );
  return [
    { label: "Amount", value: formatMoney(d.amount_pence ?? 0) },
    { label: "Received", value: d.received_on ? formatDate(d.received_on) : "" },
    { label: "Held by", value: d.held_by ? HELD_BY_LABELS[d.held_by] : "" },
    ...(d.scheme_name ? [{ label: "Scheme", value: d.scheme_name }] : []),
    ...(d.reference ? [{ label: "Reference", value: d.reference }] : []),
    { label: "Protected on", value: protectedValue },
    ...(d.information_given_on ? [{ label: "Information given on", value: formatDate(d.information_given_on) }] : []),
    ...(d.note ? [{ label: "Note", value: <span className="whitespace-pre-wrap">{d.note}</span> }] : []),
  ];
}

/** Mounted only while open, so its fields start from the record each time. */
function DepositDialog({ deposit, onClose }: { deposit: Deposit; onClose: () => void }) {
  const selfManaged = useSelfManaged();
  const [amount, setAmount] = useState(deposit.amount_pence ? penceToPounds(deposit.amount_pence) : "");
  const [receivedOn, setReceivedOn] = useState(deposit.received_on ?? deposit.today);
  const [heldBy, setHeldBy] = useState<string>(deposit.held_by ?? "");
  const [scheme, setScheme] = useState(deposit.scheme_name);
  const [reference, setReference] = useState(deposit.reference);
  const [protectedOn, setProtectedOn] = useState(deposit.protected_on ?? "");
  const [givenOn, setGivenOn] = useState(deposit.information_given_on ?? "");
  const [note, setNote] = useState(deposit.note);
  const [problems, setProblems] = useState<Problems>({});
  const refresh = useRefreshDeposit(deposit.tenancy_id);
  const toast = useToast();
  const save = useMutation({
    networkMode: "always",
    mutationFn: async () =>
      unwrap(
        await api.PUT("/api/v1/tenancies/{tenancy_id}/deposit", {
          params: { path: { tenancy_id: deposit.tenancy_id } },
          body: {
            amount_pence: poundsToPence(amount),
            received_on: receivedOn,
            held_by: heldBy,
            scheme_name: scheme.trim(),
            reference: reference.trim(),
            protected_on: protectedOn || null,
            information_given_on: givenOn || null,
            note: note.trim(),
          },
        }),
      ),
    onSuccess: async () => {
      await refresh();
      toast.show("Deposit saved");
      onClose();
    },
  });
  const server = fieldErrors(save.error);
  const shown = (field: string) => problems[field] ?? server[field];
  const title = deposit.recorded ? "Edit the deposit" : "Record the deposit";
  return (
    <Dialog open panel title={title} onClose={save.isPending ? () => {} : onClose}>
      <form
        noValidate
        className="space-y-3"
        onSubmit={(e) => {
          e.preventDefault();
          const pence = poundsToPence(amount);
          const next: Problems = {
            amount_pence: pence === null || pence < 1 || pence > MAX_AMOUNT_PENCE ? AMOUNT_MESSAGE : undefined,
            received_on: !receivedOn
              ? "Enter the date the deposit was received"
              : receivedOn > deposit.today
                ? "A deposit cannot be dated in the future"
                : receivedOn < deposit.earliest_received_on
                  ? `Enter a date on or after ${formatDate(deposit.earliest_received_on)}`
                  : undefined,
            held_by: heldBy ? undefined : "Choose who holds the deposit",
            scheme_name: heldBy === "scheme" && !scheme.trim() ? "Enter the scheme name" : scheme.trim().length > MAX_SCHEME_NAME ? "Enter up to 100 characters" : undefined,
            reference: reference.trim().length > MAX_REFERENCE ? "Enter up to 100 characters" : undefined,
            protected_on: !protectedOn
              ? undefined
              : protectedOn > deposit.today
                ? "A protection date cannot be in the future"
                : receivedOn && protectedOn < receivedOn
                  ? "The protection date cannot be before the deposit was received"
                  : undefined,
            information_given_on: !givenOn
              ? undefined
              : givenOn > deposit.today
                ? "The date the information was given cannot be in the future"
                : receivedOn && givenOn < receivedOn
                  ? "The date the information was given cannot be before the deposit was received"
                  : undefined,
            note: note.trim().length > MAX_NOTE ? "Enter up to 500 characters" : undefined,
          };
          setProblems(next);
          if (Object.values(next).every((v) => v === undefined)) save.mutate();
        }}
      >
        <TextField label="Amount (£)" name="amount_pence" value={amount} onChange={setAmount} inputMode="decimal" required error={shown("amount_pence")} />
        <DateField label="Date received" name="received_on" value={receivedOn} onChange={setReceivedOn} min={deposit.earliest_received_on} max={deposit.today} required error={shown("received_on")} />
        <SelectField label="Who holds it" name="held_by" value={heldBy} onChange={setHeldBy} options={heldByOptions(selfManaged)} required error={shown("held_by")} />
        <TextField
          label="Scheme name"
          name="scheme_name"
          value={scheme}
          onChange={setScheme}
          maxLength={MAX_SCHEME_NAME}
          hint="Required when a scheme holds it. Also for an insured scheme when the landlord or agency holds the money."
          error={shown("scheme_name")}
        />
        <TextField label="Reference (optional)" name="reference" value={reference} onChange={setReference} maxLength={MAX_REFERENCE} hint="For example the scheme's certificate number" error={shown("reference")} />
        <DateField label="Protected on (optional)" name="protected_on" value={protectedOn} onChange={setProtectedOn} min={receivedOn || undefined} max={deposit.today} error={shown("protected_on")} />
        <DateField label="Deposit information given on (optional)" name="information_given_on" value={givenOn} onChange={setGivenOn} min={receivedOn || undefined} max={deposit.today} error={shown("information_given_on")} />
        <TextArea label="Note (optional)" name="note" value={note} onChange={setNote} maxLength={MAX_NOTE} rows={3} hint="Tenants and landlords who can see this tenancy can read the note." error={shown("note")} />
        <FormError error={Object.keys(server).length ? null : save.error} fallback="Could not save the deposit" />
        <div className="flex justify-end gap-2">
          <Button type="button" variant="secondary" disabled={save.isPending} onClick={onClose}>
            Cancel
          </Button>
          <Button type="submit" loading={save.isPending}>
            Save
          </Button>
        </div>
      </form>
    </Dialog>
  );
}

/** Certificate files: uploaded (cleaned and checked), then added to the deposit in one call. */
function DepositFiles({ deposit }: { deposit: Deposit }) {
  const [uploads, setUploads] = useState<Upload[]>([]);
  const refresh = useRefreshDeposit(deposit.tenancy_id);
  const toast = useToast();
  // The button disables on the next render; a fast double click lands before it, so the first click also
  // sets a flag.
  const sending = useRef(false);
  const room = Math.min(DEPOSIT_FILES_PER_BATCH, MAX_DEPOSIT_FILES - deposit.files.length);
  const attach = useMutation({
    networkMode: "always",
    mutationFn: async () =>
      unwrap(
        await api.POST("/api/v1/tenancies/{tenancy_id}/deposit/files", {
          params: { path: { tenancy_id: deposit.tenancy_id } },
          body: { file_ids: readyIds(uploads) },
        }),
      ),
    onSuccess: async () => {
      setUploads([]);
      await refresh();
      toast.show("Files added to the deposit");
    },
  });
  // A refused or failed file stays listed (removable) but does not hold back the accepted ones;
  // only a file still uploading does.
  const ready = readyIds(uploads).length > 0 && !uploads.some((u) => !u.file && !u.error);

  return (
    <div className="space-y-2">
      <EvidenceUploader
        label="Add certificate files"
        hint="Photos or PDFs, up to 5 at a time and 10 in all."
        uploads={uploads}
        onChange={(change) => setUploads(change)}
        maxFiles={room}
        batchMessage="You can add up to 5 files at a time"
        presign={async (file) =>
          unwrap(
            await api.POST("/api/v1/tenancies/{tenancy_id}/deposit/files/presign", {
              params: { path: { tenancy_id: deposit.tenancy_id } },
              body: { filename: file.name, size_bytes: file.size },
            }),
          )
        }
      />
      {uploads.length > 0 && (
        <Button variant="secondary" disabled={!ready} loading={attach.isPending} onClick={() => {
            if (sending.current) return;
            sending.current = true;
            attach.mutate(undefined, { onSettled: () => (sending.current = false) });
          }}>
          Add to the deposit
        </Button>
      )}
      <FormError error={attach.error} fallback="Could not add the files" />
    </div>
  );
}

/** The deposit card on a tenancy page and on My tenancy. A failed load says so; it never reads as
 * "No deposit recorded". */
export function TenancyDepositCard({ tenancyId }: { tenancyId: string }) {
  const query = useDeposit(tenancyId);
  const [editing, setEditing] = useState(false);
  const d = query.data;
  return (
    <Card title="Deposit">
      {query.isPending ? (
        <Spinner />
      ) : query.isError || !d ? (
        <div className="space-y-2">
          <p className="text-sm text-body">{errorText(query.error, "Couldn't load the deposit record.")}</p>
          <Button variant="secondary" onClick={() => void query.refetch()}>
            Retry
          </Button>
        </div>
      ) : (
        <div className="space-y-3">
          {d.purged ? (
            <p className="text-sm text-body">This deposit record was removed under the retention policy. The amount and dates are kept.</p>
          ) : null}
          {d.recorded ? <KeyValue rows={rows(d)} /> : <p className="text-sm text-body">No deposit recorded</p>}
          {d.carried_to_renewal && (
            <p role="note" className="text-sm font-semibold text-navy">
              Carried over to the renewal
            </p>
          )}
          {/* Everyone is told; the link is for those sent the earlier tenancy's id (not tenants). */}
          {d.carried_from_earlier_tenancy && (
            <p className="text-sm text-body">
              <span>Carried over from the tenancy this renews, where the certificate files stay.</span>
              {d.carried_from_tenancy_id && (
                <>
                  {" "}
                  <Link className={`${TAP_TARGET} font-semibold text-primary`} to={`/tenancies/${d.carried_from_tenancy_id}`}>
                    Open the earlier tenancy
                  </Link>
                </>
              )}
            </p>
          )}
          {d.files.length > 0 && <FileGallery files={d.files} label="Certificate files" />}
          <p className="text-xs text-body">{RECORD_ONLY}</p>
          <div className="flex flex-wrap gap-2">
            {d.can_record && <Button onClick={() => setEditing(true)}>Record the deposit</Button>}
            {d.can_edit && (
              <Button variant="secondary" onClick={() => setEditing(true)}>
                Edit
              </Button>
            )}
          </div>
          {d.can_add_files && <DepositFiles deposit={d} />}
          {editing && <DepositDialog deposit={d} onClose={() => setEditing(false)} />}
        </div>
      )}
    </Card>
  );
}
