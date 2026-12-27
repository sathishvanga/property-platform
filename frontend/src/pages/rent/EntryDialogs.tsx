import { useMutation } from "@tanstack/react-query";
import { useState } from "react";
import { api } from "@/api/client";
import { ApiError, fieldErrors, unwrap } from "@/api/errors";
import { formatDate, formatMoney, poundsToPence } from "@/lib/format";
import { Button, DateField, Dialog, FormError, SelectField, TextArea, TextField, useToast } from "@/ui";
import { AMOUNT_MESSAGE, KIND_LABELS, MAX_AMOUNT_PENCE, MAX_NOTE, MAX_REFERENCE, METHOD_OPTIONS } from "./labels";
import { useRefreshRent, type RentEntry } from "./queries";
import { newRequestKey } from "./requestKey";

type Problems = Record<string, string | undefined>;

function amountProblem(text: string): string | undefined {
  const pence = poundsToPence(text);
  return pence === null || pence < 1 || pence > MAX_AMOUNT_PENCE ? AMOUNT_MESSAGE : undefined;
}

type DateRange = { earliest: string; latest: string };

/** The account's limits, also enforced by the API. ISO dates compare as text. */
function outOfRange(value: string, { earliest, latest }: DateRange): string | undefined {
  if (value < earliest) return `Enter a date on or after ${formatDate(earliest)}`;
  if (value > latest) return `Enter a date on or before ${formatDate(latest)}`;
  return undefined;
}

/** A 409 will be refused again however often it is sent: above all a duplicate, which means the
 * money is already recorded. */
function isRefused(error: unknown): boolean {
  return error instanceof ApiError && error.problem.status === 409;
}

/** A write in flight cannot be dismissed (Cancel, Escape or the backdrop): its outcome would be
 * lost and the same money could be entered again. */
const stayOpen = () => {};

/** React Query pauses a mutation while the browser reports itself offline, which would leave the
 * dialog locked with no outcome. A save is sent at once instead, so offline it fails with a
 * message and keeps what was typed and its request key for the retry. */
const SEND_NOW = "always" as const;

function Actions({ saving, refused = false, submitLabel, onClose }: { saving: boolean; refused?: boolean; submitLabel: string; onClose: () => void }) {
  return (
    <div className="flex justify-end gap-2">
      <Button type="button" variant="secondary" disabled={saving} onClick={onClose}>
        {refused ? "Close" : "Cancel"}
      </Button>
      {!refused && (
        <Button type="submit" loading={saving}>
          {submitLabel}
        </Button>
      )}
    </div>
  );
}

/** Mounted only while open: its fields and its request key start fresh on each opening and are
 * never refilled from refetched data. A failed save keeps what was typed and the same key, so a
 * retry of a payment that did reach the server is refused instead of recorded twice. It also
 * refreshes the ledger, because a lost response may hide a write that succeeded. */
export function PaymentDialog({ tenancyId, today, earliest, onClose }: { tenancyId: string; today: string; earliest: string; onClose: () => void }) {
  const [requestKey] = useState(newRequestKey);
  const [amount, setAmount] = useState("");
  const [receivedOn, setReceivedOn] = useState(today);
  const [method, setMethod] = useState("");
  const [reference, setReference] = useState("");
  const [problems, setProblems] = useState<Problems>({});
  const refresh = useRefreshRent(tenancyId);
  const toast = useToast();
  const save = useMutation({
    networkMode: SEND_NOW,
    mutationFn: async () =>
      unwrap(
        await api.POST("/api/v1/tenancies/{tenancy_id}/rent/payments", {
          params: { path: { tenancy_id: tenancyId } },
          body: {
            request_key: requestKey,
            amount_pence: poundsToPence(amount),
            received_on: receivedOn,
            method,
            reference: reference.trim(),
          },
        }),
      ),
    onSuccess: async (entry) => {
      await refresh();
      toast.show(`Payment of ${formatMoney(entry.amount_pence)} recorded${entry.receipt_number ? `, receipt ${entry.receipt_number}` : ""}`);
      onClose();
    },
    // Not awaited: the message must not wait for a refetch that may be failing too.
    onError: () => void refresh(),
  });
  const refused = isRefused(save.error);
  const server = fieldErrors(save.error);
  const shown = (field: string) => problems[field] ?? server[field];
  return (
    <Dialog open panel title="Record a payment" onClose={save.isPending ? stayOpen : onClose}>
      <form
        noValidate
        className="space-y-3"
        onSubmit={(e) => {
          e.preventDefault();
          if (refused) return;
          const next: Problems = {
            amount_pence: amountProblem(amount),
            received_on: !receivedOn ? "Enter the date the payment was received" : receivedOn > today ? "A payment cannot be dated in the future" : outOfRange(receivedOn, { earliest, latest: today }),
            method: method ? undefined : "Choose how it was paid",
            reference: reference.trim().length > MAX_REFERENCE ? "Enter up to 100 characters" : undefined,
          };
          setProblems(next);
          if (Object.values(next).every((v) => v === undefined)) save.mutate();
        }}
      >
        <TextField label="Amount (£)" name="amount_pence" value={amount} onChange={setAmount} inputMode="decimal" required error={shown("amount_pence")} />
        <DateField label="Date received" name="received_on" value={receivedOn} onChange={setReceivedOn} min={earliest} max={today} required error={shown("received_on")} />
        <SelectField label="How it was paid" name="method" value={method} onChange={setMethod} options={METHOD_OPTIONS} required error={shown("method")} />
        <TextField label="Reference (optional)" name="reference" value={reference} onChange={setReference} maxLength={MAX_REFERENCE} hint="For example the bank reference" error={shown("reference")} />
        <FormError error={Object.keys(server).length ? null : save.error} fallback="Could not record the payment" />
        <Actions saving={save.isPending} refused={refused} submitLabel="Record payment" onClose={onClose} />
      </form>
    </Dialog>
  );
}

export function AdjustmentDialog({ tenancyId, today, range, onClose }: { tenancyId: string; today: string; range: DateRange; onClose: () => void }) {
  const [requestKey] = useState(newRequestKey);
  const [kind, setKind] = useState("");
  const [amount, setAmount] = useState("");
  const [effectiveOn, setEffectiveOn] = useState(today);
  const [note, setNote] = useState("");
  const [problems, setProblems] = useState<Problems>({});
  const refresh = useRefreshRent(tenancyId);
  const toast = useToast();
  const save = useMutation({
    networkMode: SEND_NOW,
    mutationFn: async () =>
      unwrap(
        await api.POST("/api/v1/tenancies/{tenancy_id}/rent/adjustments", {
          params: { path: { tenancy_id: tenancyId } },
          body: { request_key: requestKey, kind, amount_pence: poundsToPence(amount), effective_on: effectiveOn, note: note.trim() },
        }),
      ),
    onSuccess: async (entry) => {
      await refresh();
      toast.show(`${KIND_LABELS[entry.kind]} of ${formatMoney(entry.amount_pence)} added`);
      onClose();
    },
    // Not awaited: the message must not wait for a refetch that may be failing too.
    onError: () => void refresh(),
  });
  const refused = isRefused(save.error);
  const server = fieldErrors(save.error);
  const shown = (field: string) => problems[field] ?? server[field];
  return (
    <Dialog open panel title="Add an adjustment" onClose={save.isPending ? stayOpen : onClose}>
      <form
        noValidate
        className="space-y-3"
        onSubmit={(e) => {
          e.preventDefault();
          if (refused) return;
          const length = note.trim().length;
          const next: Problems = {
            kind: kind ? undefined : "Choose a credit or an extra charge",
            amount_pence: amountProblem(amount),
            effective_on: effectiveOn ? outOfRange(effectiveOn, range) : "Choose a date",
            note: length === 0 ? "Give a reason for the adjustment" : length > MAX_NOTE ? "Enter up to 500 characters" : undefined,
          };
          setProblems(next);
          if (Object.values(next).every((v) => v === undefined)) save.mutate();
        }}
      >
        <SelectField
          label="Type"
          name="kind"
          value={kind}
          onChange={setKind}
          required
          options={[
            { value: "", label: "Choose a credit or an extra charge" },
            { value: "credit", label: "Credit (reduces what is owed)" },
            { value: "debit", label: "Extra charge (adds to what is owed)" },
          ]}
          error={shown("kind")}
        />
        <TextField label="Amount (£)" name="amount_pence" value={amount} onChange={setAmount} inputMode="decimal" required error={shown("amount_pence")} />
        <DateField label="Date" name="effective_on" value={effectiveOn} onChange={setEffectiveOn} min={range.earliest} max={range.latest} required error={shown("effective_on")} />
        <TextArea label="Reason" name="note" value={note} onChange={setNote} maxLength={MAX_NOTE} rows={3} required error={shown("note")} />
        <FormError error={Object.keys(server).length ? null : save.error} fallback="Could not add the adjustment" />
        <Actions saving={save.isPending} refused={refused} submitLabel="Add adjustment" onClose={onClose} />
      </form>
    </Dialog>
  );
}

export function ReverseDialog({ entry, onClose }: { entry: RentEntry; onClose: () => void }) {
  const [reason, setReason] = useState("");
  const [problem, setProblem] = useState<string | undefined>();
  const refresh = useRefreshRent(entry.tenancy_id);
  const toast = useToast();
  const save = useMutation({
    networkMode: SEND_NOW,
    mutationFn: async () =>
      unwrap(
        await api.POST("/api/v1/rent/entries/{entry_id}/reverse", {
          params: { path: { entry_id: entry.id } },
          body: { reason: reason.trim() },
        }),
      ),
    onSuccess: async () => {
      await refresh();
      toast.show(`${KIND_LABELS[entry.kind]} reversed`);
      onClose();
    },
    onError: () => void refresh(),
  });
  const server = fieldErrors(save.error).reason;
  return (
    <Dialog open form title={`Reverse this ${KIND_LABELS[entry.kind].toLowerCase()}?`} onClose={save.isPending ? stayOpen : onClose}>
      <form
        noValidate
        className="space-y-3"
        onSubmit={(e) => {
          e.preventDefault();
          const length = reason.trim().length;
          const next = length === 0 ? "Give a reason" : length > MAX_NOTE ? "Enter up to 500 characters" : undefined;
          setProblem(next);
          if (!next) save.mutate();
        }}
      >
        <p className="text-sm text-body">
          {formatMoney(entry.amount_pence)} stays in the ledger, marked reversed, and no longer counts.
          {entry.kind === "payment" && " Its receipt is marked cancelled."}
        </p>
        <TextArea label="Reason" name="reason" value={reason} onChange={setReason} maxLength={MAX_NOTE} rows={3} required error={problem ?? server} />
        <FormError error={server ? null : save.error} fallback="Could not reverse the entry" />
        <Actions saving={save.isPending} submitLabel="Reverse" onClose={onClose} />
      </form>
    </Dialog>
  );
}
