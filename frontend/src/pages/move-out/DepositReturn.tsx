import { useMutation } from "@tanstack/react-query";
import { useState } from "react";
import { Link } from "react-router-dom";
import { api } from "@/api/client";
import { fieldErrors, unwrap } from "@/api/errors";
import { formatDate, formatMoney, poundsToPence } from "@/lib/format";
import { toOptions } from "@/lib/labels";
import { Button, Card, Dialog, FormError, KeyValue, SelectField, TextArea, TextField, useToast } from "@/ui";
import { HELD_BY_LABELS } from "../rent/deposit";
import { AMOUNT_MESSAGE, MAX_AMOUNT_PENCE } from "../rent/labels";
import { newRequestKey } from "../rent/requestKey";
import { DEDUCTION_CATEGORY_LABELS, DEPOSIT_RESPONSE_LABELS, MAX_DESCRIPTION, MAX_NOTE, NOT_RECORDED, NO_MONEY_MOVES } from "./labels";
import { useRefreshTenancy, useSendOnce, type DepositDeduction, type DepositReturn, type MoveOut } from "./queries";

type Problems = Record<string, string | undefined>;
const ABOVE = "Deductions cannot be more than the deposit recorded";

function DialogActions({ pending, onClose, label }: { pending: boolean; onClose: () => void; label: string }) {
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

/** Spec 9, D14 and D15: a proposed deduction, capped at the deposit. The request key stops a double submit. */
function AddDeductionDialog({ moveOut, deposit, onClose }: { moveOut: MoveOut; deposit: DepositReturn; onClose: () => void }) {
  const [category, setCategory] = useState("");
  const [description, setDescription] = useState("");
  const [amount, setAmount] = useState("");
  const [requestKey] = useState(newRequestKey);
  const [problems, setProblems] = useState<Problems>({});
  const refresh = useRefreshTenancy(moveOut.tenancy_id);
  const sendOnce = useSendOnce();
  const toast = useToast();
  const save = useMutation({
    networkMode: "always",
    mutationFn: async () =>
      unwrap(
        await api.POST("/api/v1/tenancies/{tenancy_id}/deposit/deductions", {
          params: { path: { tenancy_id: moveOut.tenancy_id } },
          body: { request_key: requestKey, category, description: description.trim(), amount_pence: poundsToPence(amount) },
        }),
      ),
    onSuccess: async () => {
      onClose();
      await refresh();
      toast.show("Deduction recorded");
    },
  });
  const server = fieldErrors(save.error);
  const shown = (field: string) => problems[field] ?? server[field];
  const room = Math.max(0, (deposit.amount_pence ?? 0) - deposit.deductions_pence);
  return (
    <Dialog open panel title="Add deduction" onClose={save.isPending ? () => {} : onClose}>
      <form
        noValidate
        className="space-y-3"
        onSubmit={(e) => {
          e.preventDefault();
          const pence = poundsToPence(amount);
          const next: Problems = {
            category: category ? undefined : "Choose what the deduction is for",
            description: !description.trim()
              ? "Describe the deduction"
              : description.trim().length > MAX_DESCRIPTION
                ? "Enter up to 200 characters"
                : undefined,
            amount_pence: pence === null || pence < 1 || pence > MAX_AMOUNT_PENCE ? AMOUNT_MESSAGE : pence > room ? ABOVE : undefined,
          };
          setProblems(next);
          if (Object.values(next).every((v) => v === undefined)) sendOnce(save);
        }}
      >
        <p className="text-sm text-body">
          What you propose to keep from the deposit. Tenants can see it. A rent deduction does not change the rent balance.
        </p>
        <SelectField
          label="For"
          name="category"
          value={category}
          onChange={setCategory}
          options={[{ value: "", label: "Choose what the deduction is for" }, ...toOptions(DEDUCTION_CATEGORY_LABELS)]}
          required
          error={shown("category")}
        />
        <TextField label="Description" name="description" value={description} onChange={setDescription} maxLength={MAX_DESCRIPTION} required error={shown("description")} />
        <TextField
          label="Amount (£)"
          name="amount_pence"
          value={amount}
          onChange={setAmount}
          inputMode="decimal"
          maxLength={13}
          required
          hint={`Up to ${formatMoney(room)} is left of the deposit`}
          error={shown("amount_pence")}
        />
        <FormError error={Object.keys(server).length ? null : save.error} fallback="Could not record the deduction" />
        <DialogActions pending={save.isPending} onClose={onClose} label="Save" />
      </form>
    </Dialog>
  );
}

/** A deduction is never edited: it is reversed once, with a reason, and stays on the list struck through. */
function ReverseDeductionDialog({ moveOut, line, onClose }: { moveOut: MoveOut; line: DepositDeduction; onClose: () => void }) {
  const [reason, setReason] = useState("");
  const [problem, setProblem] = useState<string | undefined>();
  const refresh = useRefreshTenancy(moveOut.tenancy_id);
  const sendOnce = useSendOnce();
  const toast = useToast();
  const save = useMutation({
    networkMode: "always",
    mutationFn: async () =>
      unwrap(
        await api.POST("/api/v1/deposit-deductions/{deduction_id}/reverse", {
          params: { path: { deduction_id: line.id } },
          body: { reason: reason.trim() },
        }),
      ),
    onSuccess: async () => {
      onClose();
      await refresh();
      toast.show("Deduction reversed");
    },
  });
  const server = fieldErrors(save.error);
  return (
    <Dialog open form title="Reverse this deduction" onClose={save.isPending ? () => {} : onClose}>
      <form
        noValidate
        className="space-y-3"
        onSubmit={(e) => {
          e.preventDefault();
          const next = !reason.trim() ? "Give a reason" : reason.trim().length > MAX_NOTE ? "Enter up to 500 characters" : undefined;
          setProblem(next);
          if (!next) sendOnce(save);
        }}
      >
        <p className="text-sm text-body">
          {DEDUCTION_CATEGORY_LABELS[line.category]}: {line.description}, {formatMoney(line.amount_pence)}. The line stays on the list, struck through.
        </p>
        <TextArea label="Reason" name="reason" value={reason} onChange={setReason} maxLength={MAX_NOTE} rows={3} required error={problem ?? server.reason} />
        <FormError error={Object.keys(server).length ? null : save.error} fallback="Could not reverse the deduction" />
        <DialogActions pending={save.isPending} onClose={onClose} label="Reverse" />
      </form>
    </Dialog>
  );
}

function Lines({ moveOut, lines }: { moveOut: MoveOut; lines: DepositDeduction[] }) {
  const [reversing, setReversing] = useState<DepositDeduction | null>(null);
  if (lines.length === 0) return <p className="text-sm text-body">No deductions recorded</p>;
  return (
    <>
      <ul className="divide-y divide-surface text-sm" aria-label="Deductions">
        {lines.map((d) => (
          <li key={d.id} className="flex flex-wrap items-center justify-between gap-2 py-2.5">
            <span className={`min-w-0 flex-1 [overflow-wrap:anywhere] ${d.reversed ? "text-body line-through" : "text-navy"}`}>
              {DEDUCTION_CATEGORY_LABELS[d.category]}: {d.description}
            </span>
            <span className="flex items-center gap-2">
              <span className={d.reversed ? "text-body line-through" : "font-semibold text-navy"}>{formatMoney(d.amount_pence)}</span>
              {d.can_reverse && (
                <Button variant="secondary" aria-label={`Reverse ${DEDUCTION_CATEGORY_LABELS[d.category]}: ${d.description}`} onClick={() => setReversing(d)}>
                  Reverse
                </Button>
              )}
            </span>
            {d.reversed && <span className="w-full text-xs text-body">{d.reversal_reason ? `Reversed: ${d.reversal_reason}` : "Reversed"}</span>}
          </li>
        ))}
      </ul>
      {reversing && <ReverseDeductionDialog moveOut={moveOut} line={reversing} onClose={() => setReversing(null)} />}
    </>
  );
}

/** Spec 9, D14 and D22: the deposit return summary, worked out by the server when opened. */
export function DepositReturnCard({ moveOut }: { moveOut: MoveOut }) {
  const [adding, setAdding] = useState(false);
  const d = moveOut.deposit;
  if (!d) return null;
  return (
    <Card title="Deposit return">
      <div className="space-y-3">
        {d.carried_over_to_renewal ? (
          <p className="text-sm text-body">Carried over to the renewal.</p>
        ) : !d.recorded ? (
          <p className="text-sm text-body">{moveOut.can_edit ? "No deposit recorded. Record it in the Deposit card first." : "No deposit recorded."}</p>
        ) : (
          <>
            <KeyValue
              rows={[
                { label: "Deposit", value: formatMoney(d.amount_pence ?? 0), nowrap: true },
                { label: "Held by", value: d.held_by ? (HELD_BY_LABELS[d.held_by] ?? d.held_by) : NOT_RECORDED },
                ...(d.scheme_name ? [{ label: "Scheme", value: d.scheme_name }] : []),
              ]}
            />
            {d.carried_from_earlier_tenancy && (
              <p className="text-xs text-body">
                <span>Carried over from the tenancy this one renews.</span>
                {d.carried_from_tenancy_id && (
                  <>
                    {" "}
                    <Link className="font-semibold text-primary underline" to={`/tenancies/${d.carried_from_tenancy_id}`}>
                      Open it
                    </Link>
                  </>
                )}
              </p>
            )}
            <h3 className="text-sm font-semibold text-navy">Proposed deductions</h3>
            <Lines moveOut={moveOut} lines={d.deductions} />
            <KeyValue
              rows={[
                { label: "Total deductions", value: formatMoney(d.deductions_pence), nowrap: true },
                { label: "Balance to return (as recorded)", value: formatMoney(d.balance_pence ?? 0), nowrap: true },
                { label: "Tenant's response", value: DEPOSIT_RESPONSE_LABELS[d.response] },
                { label: "Balance recorded as returned on", value: d.returned_on ? formatDate(d.returned_on) : NOT_RECORDED, nowrap: true },
                ...(d.rent_unpaid_pence !== null ? [{ label: "Rent due and not recorded as received", value: formatMoney(d.rent_unpaid_pence), nowrap: true }] : []),
              ]}
            />
            {d.returned_on && moveOut.can_edit && <p className="text-xs text-body">Clear the return date to change deductions.</p>}
          </>
        )}
        <p className="text-xs text-body">{NO_MONEY_MOVES}</p>
        {d.can_add_deduction && (
          <Button className="w-full md:w-auto" onClick={() => setAdding(true)}>
            Add deduction
          </Button>
        )}
        {adding && <AddDeductionDialog moveOut={moveOut} deposit={d} onClose={() => setAdding(false)} />}
      </div>
    </Card>
  );
}
