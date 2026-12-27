import { useMutation } from "@tanstack/react-query";
import { useState } from "react";
import { api } from "@/api/client";
import { fieldErrors, unwrap } from "@/api/errors";
import type { components } from "@/api/schema";
import { formatDate } from "@/lib/format";
import { toOptions } from "@/lib/labels";
import { Button, Card, DateField, Dialog, FormError, SelectField, TextArea, TextField, useToast } from "@/ui";
import { DEPOSIT_RESPONSE_LABELS, MAX_ADDRESS, MAX_KEYS_NOTE, MAX_METER_READINGS, MAX_NOTE } from "./labels";
import { useRefreshTenancy, useSendOnce, type MoveOut } from "./queries";

type Problems = Record<string, string | undefined>;
type Response = components["schemas"]["MoveOutIn"]["deposit_response"];

const FUTURE = "A date cannot be in the future";

function Actions({ pending, onClose, label = "Save" }: { pending: boolean; onClose: () => void; label?: string }) {
  return (
    <div className="flex justify-end gap-2 pt-2">
      <Button type="button" variant="secondary" disabled={pending} onClick={onClose}>
        Cancel
      </Button>
      <Button type="submit" loading={pending}>
        {label}
      </Button>
    </div>
  );
}

/** Spec 9, D10 and D14: the dated checklist, the tenant's response and the return date. Last save wins. */
export function MoveOutDetailsDialog({ moveOut, onClose }: { moveOut: MoveOut; onClose: () => void }) {
  const deposit = moveOut.deposit;
  const depositFields = deposit !== null && deposit.recorded && !deposit.carried_over_to_renewal;
  const [moveOutOn, setMoveOutOn] = useState(moveOut.move_out_on ?? "");
  const [keysOn, setKeysOn] = useState(moveOut.keys_returned_on ?? "");
  const [keysNote, setKeysNote] = useState(moveOut.keys_note);
  const [metersOn, setMetersOn] = useState(moveOut.meters_read_on ?? "");
  const [readings, setReadings] = useState(moveOut.meter_readings);
  const [response, setResponse] = useState<Response>(deposit?.response ?? "not_recorded");
  const [returnedOn, setReturnedOn] = useState(deposit?.returned_on ?? "");
  const [note, setNote] = useState(moveOut.note);
  const [problems, setProblems] = useState<Problems>({});
  const refresh = useRefreshTenancy(moveOut.tenancy_id);
  const sendOnce = useSendOnce();
  const toast = useToast();
  const save = useMutation({
    networkMode: "always",
    mutationFn: async () =>
      unwrap(
        await api.PUT("/api/v1/tenancies/{tenancy_id}/move-out", {
          params: { path: { tenancy_id: moveOut.tenancy_id } },
          body: {
            move_out_on: moveOutOn || null,
            keys_returned_on: keysOn || null,
            keys_note: keysNote.trim(),
            meters_read_on: metersOn || null,
            meter_readings: readings.trim(),
            deposit_response: response,
            deposit_returned_on: returnedOn || null,
            note: note.trim(),
          },
        }),
      ),
    onSuccess: async () => {
      onClose();
      await refresh();
      toast.show("Move-out details saved");
    },
  });
  const server = fieldErrors(save.error);
  const shown = (field: string) => problems[field] ?? server[field];
  const future = (value: string) => (value && value > moveOut.today ? FUTURE : undefined);
  return (
    <Dialog open panel title="Move-out details" onClose={save.isPending ? () => {} : onClose}>
      <form
        noValidate
        className="space-y-3"
        onSubmit={(e) => {
          e.preventDefault();
          const next: Problems = {
            keys_returned_on: future(keysOn),
            keys_note: keysNote.trim().length > MAX_KEYS_NOTE ? "Enter up to 200 characters" : undefined,
            meters_read_on: future(metersOn),
            meter_readings: readings.trim().length > MAX_METER_READINGS ? "Enter up to 500 characters" : undefined,
            deposit_returned_on: future(returnedOn),
            note: note.trim().length > MAX_NOTE ? "Enter up to 500 characters" : undefined,
          };
          setProblems(next);
          if (Object.values(next).every((v) => v === undefined)) sendOnce(save);
        }}
      >
        <p className="text-sm text-body">Leave anything you have not recorded yet empty. Each save replaces the details shown.</p>
        <DateField label="Move-out date (optional)" name="move_out_on" value={moveOutOn} onChange={setMoveOutOn} error={shown("move_out_on")} />
        <DateField label="Keys returned on" name="keys_returned_on" value={keysOn} onChange={setKeysOn} max={moveOut.today} error={shown("keys_returned_on")} />
        <TextField
          label="Keys note (optional)"
          name="keys_note"
          value={keysNote}
          onChange={setKeysNote}
          maxLength={MAX_KEYS_NOTE}
          hint="For example how many sets came back"
          error={shown("keys_note")}
        />
        <DateField label="Final meter readings taken on" name="meters_read_on" value={metersOn} onChange={setMetersOn} max={moveOut.today} error={shown("meters_read_on")} />
        <TextArea
          label="Final meter readings (optional)"
          name="meter_readings"
          value={readings}
          onChange={setReadings}
          maxLength={MAX_METER_READINGS}
          rows={3}
          error={shown("meter_readings")}
        />
        {depositFields && (
          <>
            <SelectField
              label="Tenant's response to the deposit return"
              name="deposit_response"
              value={response}
              onChange={(v) => setResponse(v as Response)}
              options={toOptions(DEPOSIT_RESPONSE_LABELS)}
            />
            <DateField
              label="Balance recorded as returned on (optional)"
              name="deposit_returned_on"
              value={returnedOn}
              onChange={setReturnedOn}
              max={moveOut.today}
              hint="The date the balance was paid back outside the app. Deductions cannot be changed while it is set."
              error={shown("deposit_returned_on")}
            />
          </>
        )}
        <TextArea
          label="Note (optional)"
          name="note"
          value={note}
          onChange={setNote}
          maxLength={MAX_NOTE}
          rows={3}
          hint="Tenants and landlords who can see this tenancy can read the note."
          error={shown("note")}
        />
        <FormError error={Object.keys(server).length ? null : save.error} fallback="Could not save the move-out details" />
        <Actions pending={save.isPending} onClose={onClose} />
      </form>
    </Dialog>
  );
}

/** Spec 9, D13: one address per move-out, never shown to landlords, removed after the kept-until date. */
export function ForwardingDialog({ moveOut, onClose }: { moveOut: MoveOut; onClose: () => void }) {
  const [address, setAddress] = useState(moveOut.forwarding?.address ?? "");
  const [problem, setProblem] = useState<string | undefined>();
  const refresh = useRefreshTenancy(moveOut.tenancy_id);
  const sendOnce = useSendOnce();
  const toast = useToast();
  const save = useMutation({
    networkMode: "always",
    mutationFn: async () =>
      unwrap(
        await api.PUT("/api/v1/tenancies/{tenancy_id}/move-out/forwarding-address", {
          params: { path: { tenancy_id: moveOut.tenancy_id } },
          body: { address: address.trim() },
        }),
      ),
    onSuccess: async () => {
      onClose();
      await refresh();
      toast.show("Forwarding address saved");
    },
  });
  const server = fieldErrors(save.error);
  const keptUntil = moveOut.forwarding?.kept_until;
  return (
    <Dialog open panel title="Forwarding address" onClose={save.isPending ? () => {} : onClose}>
      <form
        noValidate
        className="space-y-3"
        onSubmit={(e) => {
          e.preventDefault();
          const next = !address.trim() ? "Enter the forwarding address" : address.trim().length > MAX_ADDRESS ? "Enter up to 500 characters" : undefined;
          setProblem(next);
          if (!next) sendOnce(save);
        }}
      >
        <p className="text-sm text-body">
          Where to send the deposit and any final letters. Only the people who manage this tenancy and its tenants see it; landlords do not.
          {keptUntil ? ` It is kept until ${formatDate(keptUntil)}, then removed.` : " It is removed a year after the tenancy's last day."}
        </p>
        <TextArea label="Address" name="address" value={address} onChange={setAddress} maxLength={MAX_ADDRESS} rows={3} required error={problem ?? server.address} />
        <FormError error={Object.keys(server).length ? null : save.error} fallback="Could not save the forwarding address" />
        <Actions pending={save.isPending} onClose={onClose} />
      </form>
    </Dialog>
  );
}

/** Spec 9, D16 and section 6: archive after a confirmation. Never undone. */
export function ArchiveDialog({ tenancyId, onClose }: { tenancyId: string; onClose: () => void }) {
  const refresh = useRefreshTenancy(tenancyId);
  const sendOnce = useSendOnce();
  const toast = useToast();
  const archive = useMutation({
    networkMode: "always",
    mutationFn: async () => unwrap(await api.POST("/api/v1/tenancies/{tenancy_id}/archive", { params: { path: { tenancy_id: tenancyId } } })),
    onSuccess: async () => {
      onClose();
      await refresh();
      toast.show("Tenancy archived");
    },
  });
  return (
    <Dialog
      open
      title="Archive this tenancy?"
      onClose={archive.isPending ? () => {} : onClose}
      actions={
        <>
          <Button type="button" variant="secondary" disabled={archive.isPending} onClick={onClose}>
            Cancel
          </Button>
          <Button variant="destructive" loading={archive.isPending} onClick={() => sendOnce(archive)}>
            Archive
          </Button>
        </>
      }
    >
      <div className="space-y-3">
        <p>It becomes read-only history. Tenants without another tenancy here lose access. This cannot be undone.</p>
        <FormError error={archive.error} fallback="Could not archive the tenancy" />
      </div>
    </Dialog>
  );
}

/** The Archive action on an ended tenancy (spec 9, section 6). */
export function ArchiveCard({ tenancyId }: { tenancyId: string }) {
  const [open, setOpen] = useState(false);
  return (
    <Card title="Archive">
      <p className="text-sm text-body">
        When nothing more needs recording, archive the tenancy. It stays as read-only history; it is archived automatically some time after its last day.
      </p>
      <Button variant="secondary" className="mt-3 w-full md:w-auto" onClick={() => setOpen(true)}>
        Archive tenancy
      </Button>
      {open && <ArchiveDialog tenancyId={tenancyId} onClose={() => setOpen(false)} />}
    </Card>
  );
}
