import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { Link, useParams } from "react-router-dom";
import { api } from "@/api/client";
import { errorText, fieldErrors, unwrap } from "@/api/errors";
import { useAuth } from "@/auth/AuthProvider";
import { roleGroup } from "@/layout/nav";
import { formatDate, formatDateTime, formatMoney, formatRent, penceToPounds, poundsToPence } from "@/lib/format";
import { Badge, Button, Card, DateField, EmptyState, FormError, KeyValue, LoadError, PageHeader, SelectField, Spinner, TAP_TARGET, TextField, useToast } from "@/ui";
import { Forbidden } from "../Forbidden";
import { AdjustmentDialog, PaymentDialog, ReverseDialog } from "./EntryDialogs";
import { AMOUNT_MESSAGE, KIND_LABELS, MAX_AMOUNT_PENCE, METHOD_LABELS, STATUS, isCredit } from "./labels";
import { RENT_KEY, rentKey, useRentAccount, useRentEntries, type RentAccount, type RentEntry } from "./queries";
import { ReminderPause } from "./ReminderPause";

export function RentPage() {
  const { tenancyId = "" } = useParams();
  const { can } = useAuth();
  if (!can("rent.view")) return <Forbidden />;
  return <RentPageBody tenancyId={tenancyId} />;
}

/** The rent record itself. It is the tenancy's rent page, and (with its own title and no way
 * back) the tenant's Payments. */
export function RentPageBody({ tenancyId, title = "Rent", showBack = true }: { tenancyId: string; title?: string; showBack?: boolean }) {
  const { role } = useAuth();
  const query = useRentAccount(tenancyId);
  const [changing, setChanging] = useState(false);
  const [dialog, setDialog] = useState<"payment" | "adjustment" | null>(null);
  const back = roleGroup(role) === "tenant" ? "/tenancy?section=money" : `/tenancies/${tenancyId}?section=money`;
  if (query.isPending) return <Spinner />;
  // A failed background refetch keeps the page, and any open form, on the data already loaded.
  if (query.data === undefined) return <LoadError error={query.error} thing="rent record" onRetry={() => void query.refetch()} />;
  const a = query.data;
  return (
    <div className="space-y-4">
      <PageHeader back={showBack ? back : undefined} title={title} subtitle={formatRent(a.rent_pence, a.rent_frequency)} />
      {a.purged && (
        <p role="note" className="rounded-card border border-line bg-surface p-3 text-sm text-body">
          This rent record was removed under the retention policy: amounts and dates are kept, references and notes are not.
        </p>
      )}
      {!a.tracked ? (
        a.can_set_up ? (
          <SetupForm key="new" account={a} />
        ) : (
          <EmptyState title="Rent not tracked" text="Rent for this tenancy is not recorded in the app." />
        )
      ) : changing ? (
        <SetupForm key="change" account={a} onDone={() => setChanging(false)} />
      ) : (
        <Card title="Summary">
          <KeyValue
            rows={[
              { label: "Balance", value: (a.balance_pence ?? 0) < 0 ? `${formatMoney(-(a.balance_pence ?? 0))} paid ahead` : formatMoney(a.balance_pence ?? 0) },
              { label: "Arrears", value: (a.arrears_pence ?? 0) > 0 ? <Badge tone="red">{formatMoney(a.arrears_pence ?? 0)}</Badge> : "None" },
              { label: "Next due", value: a.next_due_on ? `${formatMoney(a.next_due_pence ?? 0)} on ${formatDate(a.next_due_on)}` : "Nothing scheduled" },
              { label: "First due date", value: a.first_due_on ? formatDate(a.first_due_on) : "-" },
            ]}
          />
          {(a.can_record || a.can_change_setup) && (
            <div className="mt-3 flex flex-wrap gap-2">
              {a.can_record && <Button onClick={() => setDialog("payment")}>Record a payment</Button>}
              {a.can_record && (
                <Button variant="secondary" onClick={() => setDialog("adjustment")}>
                  Add an adjustment
                </Button>
              )}
              {a.can_change_setup && (
                <Button variant="ghost" onClick={() => setChanging(true)}>
                  Change setup
                </Button>
              )}
            </div>
          )}
          <ReminderPause account={a} />
        </Card>
      )}
      {a.tracked && <Ledger tenancyId={tenancyId} />}
      {dialog === "payment" && <PaymentDialog tenancyId={tenancyId} today={a.today} earliest={a.earliest_entry_on} onClose={() => setDialog(null)} />}
      {dialog === "adjustment" && <AdjustmentDialog tenancyId={tenancyId} today={a.today} range={{ earliest: a.earliest_entry_on, latest: a.latest_adjustment_on }} onClose={() => setDialog(null)} />}
    </div>
  );
}

/** Starts from the account as it was when the form opened (its key remounts it per use) and
 * is never refilled by a refetch, so typing is never overwritten. */
function SetupForm({ account, onDone }: { account: RentAccount; onDone?: () => void }) {
  const [firstDue, setFirstDue] = useState(account.first_due_on ?? "");
  const [opening, setOpening] = useState<string>(account.opening?.kind ?? "none");
  const [amount, setAmount] = useState(account.opening ? penceToPounds(account.opening.amount_pence) : "");
  const [problems, setProblems] = useState<Record<string, string | undefined>>({});
  const queryClient = useQueryClient();
  const toast = useToast();
  const save = useMutation({
    mutationFn: async () =>
      unwrap(
        await api.PUT("/api/v1/tenancies/{tenancy_id}/rent", {
          params: { path: { tenancy_id: account.tenancy_id } },
          body: { first_due_on: firstDue || null, opening, opening_pence: opening === "none" ? null : poundsToPence(amount) },
        }),
      ),
    onSuccess: async (saved) => {
      queryClient.setQueryData(rentKey(account.tenancy_id), saved);
      await queryClient.invalidateQueries({ queryKey: rentKey(account.tenancy_id) });
      await queryClient.invalidateQueries({ queryKey: RENT_KEY });
      toast.show(account.tracked ? "Rent tracking updated" : "Rent tracking set up");
      onDone?.();
    },
  });
  const server = fieldErrors(save.error);
  const shown = (field: string) => problems[field] ?? server[field];
  return (
    <Card title={account.tracked ? "Change rent tracking" : "Set up rent tracking"}>
      <form
        noValidate
        className="space-y-3"
        onSubmit={(e) => {
          e.preventDefault();
          const pence = poundsToPence(amount);
          const next = {
            first_due_on: firstDue ? undefined : "Choose the first due date",
            opening_pence: opening !== "none" && (pence === null || pence < 1 || pence > MAX_AMOUNT_PENCE) ? AMOUNT_MESSAGE : undefined,
          };
          setProblems(next);
          if (!next.first_due_on && !next.opening_pence) save.mutate();
        }}
      >
        <p className="text-sm text-body">
          Charges of {formatRent(account.rent_pence, account.rent_frequency)} are created from the first due date, up to 35 days ahead. The app records rent; it never takes or holds money.
        </p>
        <DateField label="First due date" name="first_due_on" value={firstDue} onChange={setFirstDue} required error={shown("first_due_on")} />
        <SelectField
          label="Before tracking starts"
          name="opening"
          value={opening}
          onChange={setOpening}
          options={[
            { value: "none", label: "Nothing owed" },
            { value: "owed", label: "An amount is owed" },
            { value: "credit", label: "An amount was paid ahead" },
          ]}
          error={shown("opening")}
        />
        {opening !== "none" && (
          <TextField label="Amount (£)" name="opening_pence" value={amount} onChange={setAmount} inputMode="decimal" required error={shown("opening_pence")} />
        )}
        <FormError error={Object.keys(server).length ? null : save.error} fallback="Could not save rent tracking" />
        <div className="flex justify-end gap-2">
          {onDone && (
            <Button type="button" variant="secondary" onClick={onDone}>
              Cancel
            </Button>
          )}
          <Button type="submit" loading={save.isPending}>
            {account.tracked ? "Save changes" : "Start tracking"}
          </Button>
        </div>
      </form>
    </Card>
  );
}

/** A live charge with a reversed charge for the same date in the ledger: it was charged again, for
 * example after a scheduled end was cancelled (O3). Both lines stay; this one says why it is there. */
function restoredCharges(entries: RentEntry[]): Set<string> {
  const reversedDays = new Set(entries.filter((e) => e.kind === "charge" && e.reversed).map((e) => e.effective_on));
  return new Set(entries.filter((e) => e.kind === "charge" && !e.reversed && reversedDays.has(e.effective_on)).map((e) => e.id));
}

function EntryRow({ entry, restored, onReverse }: { entry: RentEntry; restored: boolean; onReverse: (e: RentEntry) => void }) {
  const status = entry.status ? STATUS[entry.status] : null;
  const sign = isCredit(entry.kind) ? "-" : "+";
  const details = [
    entry.method ? METHOD_LABELS[entry.method] : null,
    entry.reference || null,
    entry.note || null,
    `Recorded by ${entry.recorded_by}`,
  ].filter(Boolean);
  return (
    <li className="flex flex-wrap items-start justify-between gap-3 py-3">
      <div className="min-w-0 flex-1 space-y-0.5">
        <p className={`text-sm font-semibold text-navy ${entry.reversed ? "line-through" : ""}`}>
          {formatDate(entry.effective_on)} · {KIND_LABELS[entry.kind]} · {sign}
          {formatMoney(entry.amount_pence)}
        </p>
        <p className="text-xs text-body [overflow-wrap:anywhere]">{details.join(" · ")}</p>
        {restored && <p className="text-xs text-body">Charged again after the earlier charge for this date was reversed</p>}
        {entry.reversed && (
          <p className="text-xs text-body">
            Reversed{entry.reversed_at ? ` ${formatDateTime(entry.reversed_at)}` : ""}
            {entry.reversed_by ? ` by ${entry.reversed_by}` : ""}
            {entry.reversal_reason ? `: ${entry.reversal_reason}` : ""}
          </p>
        )}
        {entry.receipt_number && (
          <Link className={`${TAP_TARGET} text-xs font-semibold text-primary`} to={`/rent/receipts/${entry.id}`}>
            Receipt {entry.receipt_number}
          </Link>
        )}
      </div>
      <div className="flex items-center gap-2">
        {restored && <Badge tone="blue">Restored</Badge>}
        {entry.reversed ? (
          <Badge tone="gray">Reversed</Badge>
        ) : (
          status && (
            <Badge tone={status.tone}>
              {status.label}
              {entry.outstanding_pence && entry.status !== "paid" ? `: ${formatMoney(entry.outstanding_pence)} left` : ""}
            </Badge>
          )
        )}
        {entry.can_reverse && (
          <Button variant="ghost" onClick={() => onReverse(entry)}>
            Reverse
          </Button>
        )}
      </div>
    </li>
  );
}

function Ledger({ tenancyId }: { tenancyId: string }) {
  const list = useRentEntries(tenancyId);
  const [reversing, setReversing] = useState<RentEntry | null>(null);
  const restored = restoredCharges(list.items);
  return (
    <Card title="Ledger">
      {list.isLoading ? (
        <Spinner />
      ) : list.error && list.items.length === 0 ? (
        <LoadError error={list.error} thing="ledger" onRetry={list.refetch} />
      ) : list.items.length === 0 ? (
        <p className="text-sm text-body">No entries yet.</p>
      ) : (
        <ul className="divide-y divide-surface">
          {list.items.map((e) => (
            <EntryRow key={e.id} entry={e} restored={restored.has(e.id)} onReverse={setReversing} />
          ))}
        </ul>
      )}
      {!!list.error && list.items.length > 0 && (
        <div className="mt-3 flex flex-wrap items-center justify-between gap-2">
          <p role="alert" className="text-sm font-medium text-red-700">
            {errorText(list.error, "Couldn't load the latest entries.")}
          </p>
          {!list.hasMore && (
            <Button variant="secondary" onClick={list.refetch}>
              Retry
            </Button>
          )}
        </div>
      )}
      {list.hasMore && (
        <Button variant="secondary" className="mt-3 w-full" loading={list.isLoadingMore} onClick={list.loadMore}>
          Load more
        </Button>
      )}
      {reversing && <ReverseDialog entry={reversing} onClose={() => setReversing(null)} />}
    </Card>
  );
}
