import { useMutation } from "@tanstack/react-query";
import { useState } from "react";
import { api } from "@/api/client";
import { fieldErrors, unwrap } from "@/api/errors";
import { formatDate, formatMoney, poundsToPence } from "@/lib/format";
import { Button, DateField, Dialog, FormError, SelectField, TextArea, TextField, useToast } from "@/ui";
import { AMOUNT_MESSAGE, MAX_AMOUNT_PENCE, MAX_NOTE } from "./labels";
import { newRequestKey } from "./requestKey";
import { CATEGORY_LABELS, CATEGORY_OPTIONS, MAX_DESCRIPTION, useRefreshStatements, type Deduction } from "./statements";

type Problems = Record<string, string | undefined>;

function Actions({ saving, label, onClose }: { saving: boolean; label: string; onClose: () => void }) {
  return (
    <div className="flex justify-end gap-2">
      <Button type="button" variant="secondary" disabled={saving} onClick={onClose}>
        Cancel
      </Button>
      <Button type="submit" loading={saving}>
        {label}
      </Button>
    </div>
  );
}

/** Mounted only while open: a fresh request key each time, kept for a retry. */
export function DeductionDialog({ propertyId, address, today, earliest, onClose }: { propertyId: string; address: string; today: string; earliest: string; onClose: () => void }) {
  const [requestKey] = useState(newRequestKey);
  const [category, setCategory] = useState("");
  const [amount, setAmount] = useState("");
  const [datedOn, setDatedOn] = useState(today);
  const [description, setDescription] = useState("");
  const [problems, setProblems] = useState<Problems>({});
  const refresh = useRefreshStatements();
  const toast = useToast();
  const save = useMutation({
    networkMode: "always",
    mutationFn: async () =>
      unwrap(
        await api.POST("/api/v1/properties/{property_id}/rent-deductions", {
          params: { path: { property_id: propertyId } },
          body: { request_key: requestKey, category, amount_pence: poundsToPence(amount), dated_on: datedOn, description: description.trim() },
        }),
      ),
    onSuccess: async (d) => {
      await refresh();
      toast.show(`Deduction of ${formatMoney(d.amount_pence)} added`);
      onClose();
    },
    onError: () => void refresh(),
  });
  const server = fieldErrors(save.error);
  const shown = (field: string) => problems[field] ?? server[field];
  return (
    <Dialog open panel title="Add a deduction" onClose={save.isPending ? () => {} : onClose}>
      <form
        noValidate
        className="space-y-3"
        onSubmit={(e) => {
          e.preventDefault();
          const pence = poundsToPence(amount);
          const length = description.trim().length;
          const next: Problems = {
            category: category ? undefined : "Choose what the deduction is for",
            amount_pence: pence === null || pence < 1 || pence > MAX_AMOUNT_PENCE ? AMOUNT_MESSAGE : undefined,
            dated_on: !datedOn ? "Choose a date" : datedOn > today ? "A deduction cannot be dated in the future" : datedOn < earliest ? `Enter a date on or after ${formatDate(earliest)}` : undefined,
            description: length === 0 ? "Describe the deduction" : length > MAX_DESCRIPTION ? "Enter up to 200 characters" : undefined,
          };
          setProblems(next);
          if (Object.values(next).every((v) => v === undefined)) save.mutate();
        }}
      >
        <p className="text-sm text-body">{address}</p>
        <SelectField label="For" name="category" value={category} onChange={setCategory} options={CATEGORY_OPTIONS} required error={shown("category")} />
        <TextField label="Amount (£)" name="amount_pence" value={amount} onChange={setAmount} inputMode="decimal" required error={shown("amount_pence")} />
        <DateField label="Date" name="dated_on" value={datedOn} onChange={setDatedOn} min={earliest} max={today} required error={shown("dated_on")} />
        <TextField label="Description" name="description" value={description} onChange={setDescription} maxLength={MAX_DESCRIPTION} required error={shown("description")} />
        <FormError error={Object.keys(server).length ? null : save.error} fallback="Could not add the deduction" />
        <Actions saving={save.isPending} label="Add deduction" onClose={onClose} />
      </form>
    </Dialog>
  );
}

export function ReverseDeductionDialog({ deduction, onClose }: { deduction: Deduction; onClose: () => void }) {
  const [reason, setReason] = useState("");
  const [problem, setProblem] = useState<string | undefined>();
  const refresh = useRefreshStatements();
  const toast = useToast();
  const save = useMutation({
    networkMode: "always",
    mutationFn: async () =>
      unwrap(
        await api.POST("/api/v1/rent-deductions/{deduction_id}/reverse", {
          params: { path: { deduction_id: deduction.id } },
          body: { reason: reason.trim() },
        }),
      ),
    onSuccess: async () => {
      await refresh();
      toast.show("Deduction reversed");
      onClose();
    },
    onError: () => void refresh(),
  });
  const server = fieldErrors(save.error).reason;
  return (
    <Dialog open form title="Reverse this deduction?" onClose={save.isPending ? () => {} : onClose}>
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
          {CATEGORY_LABELS[deduction.category]} of {formatMoney(deduction.amount_pence)} stays on statements, marked reversed, and no longer counts.
        </p>
        <TextArea label="Reason" name="reason" value={reason} onChange={setReason} maxLength={MAX_NOTE} rows={3} required error={problem ?? server} />
        <FormError error={server ? null : save.error} fallback="Could not reverse the deduction" />
        <Actions saving={save.isPending} label="Reverse" onClose={onClose} />
      </form>
    </Dialog>
  );
}
