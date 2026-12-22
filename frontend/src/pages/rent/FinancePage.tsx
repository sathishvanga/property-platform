import { useEffect, useState } from "react";
import { errorText } from "@/api/errors";
import { useAuth } from "@/auth/AuthProvider";
import { formatDate, formatDateTime, formatMoney, londonTodayIso } from "@/lib/format";
import { Forbidden } from "@/pages/Forbidden";
import { Badge, Button, Card, DateField, EmptyState, KeyValue, PageHeader, SelectField, Spinner } from "@/ui";
import { problemMessage } from "@/lib/download";
import { DeductionDialog, ReverseDeductionDialog } from "./DeductionDialogs";
import { ExportsCard, useStatementDownload } from "./ExportsCard";
import { METHOD_LABELS } from "./labels";
import {
  CATEGORY_LABELS,
  RECORD_NOTICE,
  addMonths,
  monthStart,
  periodProblems,
  useLandlords,
  useStatement,
  type Deduction,
  type Statement,
  type StatementProperty,
} from "./statements";

function Totals({ received, deductions, net }: { received: number; deductions: number; net: number }) {
  return (
    <KeyValue
      rows={[
        { label: "Rent received", value: formatMoney(received) },
        { label: "Deductions", value: formatMoney(deductions) },
        { label: "Net", value: net < 0 ? `-${formatMoney(-net)}` : formatMoney(net) },
      ]}
    />
  );
}

function PropertySection({ p, today, canAdd, onReverse }: { p: StatementProperty; today: string; canAdd: boolean; onReverse: (d: Deduction) => void }) {
  const [adding, setAdding] = useState(false);
  return (
    <Card title={p.address}>
      <div className="space-y-3">
        {p.shared && <Badge tone="blue">Shared with other landlords</Badge>}
        <h3 className="text-sm font-semibold text-navy">Rent received</h3>
        {p.payments.length === 0 ? (
          <p className="text-sm text-body">No payments recorded in this period</p>
        ) : (
          <ul aria-label={`Rent received at ${p.address}`} className="space-y-1 text-sm">
            {p.payments.map((x) => (
              <li key={x.id} className="flex flex-wrap items-center justify-between gap-2">
                <span>
                  {formatDate(x.received_on)} · <span>{x.receipt_number}</span> · {METHOD_LABELS[x.method]}
                  {x.lead_tenant_name ? ` · ${x.lead_tenant_name}` : ""}
                </span>
                <span className="flex items-center gap-2">
                  {x.reversed && <Badge tone="red">Reversed</Badge>}
                  <span className={x.reversed ? "line-through" : ""}>{formatMoney(x.amount_pence)}</span>
                </span>
              </li>
            ))}
          </ul>
        )}
        <h3 className="text-sm font-semibold text-navy">Deductions</h3>
        {p.deductions.length === 0 ? (
          <p className="text-sm text-body">No deductions in this period</p>
        ) : (
          <ul aria-label={`Deductions at ${p.address}`} className="space-y-1 text-sm">
            {p.deductions.map((d) => (
              <li key={d.id} className="flex flex-wrap items-center justify-between gap-2">
                <span>
                  {formatDate(d.dated_on)} · {CATEGORY_LABELS[d.category]}
                  {d.description ? `: ${d.description}` : ""}
                  {d.reversed && d.reversal_reason ? ` (reversed: ${d.reversal_reason})` : ""}
                </span>
                <span className="flex items-center gap-2">
                  {d.reversed && <Badge tone="red">Reversed</Badge>}
                  <span className={d.reversed ? "line-through" : ""}>{formatMoney(d.amount_pence)}</span>
                  {d.can_reverse && (
                    <Button variant="secondary" aria-label={`Reverse deduction ${d.description || CATEGORY_LABELS[d.category]}`} onClick={() => onReverse(d)}>
                      Reverse
                    </Button>
                  )}
                </span>
              </li>
            ))}
          </ul>
        )}
        <Totals received={p.received_pence} deductions={p.deductions_pence} net={p.net_pence} />
        {canAdd && (
          <Button variant="secondary" onClick={() => setAdding(true)}>
            Add a deduction
          </Button>
        )}
        {adding && <DeductionDialog propertyId={p.property_id} address={p.address} today={today} earliest={addMonths(today, -72)} onClose={() => setAdding(false)} />}
      </div>
    </Card>
  );
}

function StatementView({ s, today, onDownload }: { s: Statement; today: string; onDownload?: () => void }) {
  const [reversing, setReversing] = useState<Deduction | null>(null);
  return (
    <div className="space-y-4">
      <Card>
        <div className="space-y-2">
          <p className="text-sm font-semibold text-navy">
            {s.landlord_name} · {s.workspace_name}
          </p>
          <p className="text-sm text-body">
            {formatDate(s.period_from)} to {formatDate(s.period_to)}. Produced {formatDateTime(s.produced_at)}.
          </p>
          <p className="text-sm font-medium text-navy">{RECORD_NOTICE}</p>
          <div className="flex flex-wrap gap-2 print:hidden">
            <Button variant="secondary" onClick={() => window.print()}>
              Print
            </Button>
            {onDownload && (
              <Button variant="secondary" onClick={onDownload}>
                Download as CSV
              </Button>
            )}
          </div>
        </div>
      </Card>
      {s.properties.map((p) => (
        <PropertySection key={p.property_id} p={p} today={today} canAdd={s.can_add_deduction} onReverse={setReversing} />
      ))}
      <Card title="All properties">
        <Totals received={s.received_pence} deductions={s.deductions_pence} net={s.net_pence} />
      </Card>
      {reversing && <ReverseDeductionDialog deduction={reversing} onClose={() => setReversing(null)} />}
    </div>
  );
}

function StatementWithDownload({ s, today, landlord, from, to }: { s: Statement; today: string; landlord: string; from: string; to: string }) {
  const csv = useStatementDownload(landlord, from, to);
  return (
    <div className="space-y-2">
      <StatementView s={s} today={today} onDownload={() => csv.mutate()} />
      {csv.isError && (
        <p role="alert" className="text-sm font-medium text-red-700">
          {problemMessage(csv.error, "Could not download the statement")}
        </p>
      )}
    </div>
  );
}

/** Landlord statements (spec 6.2), worked out when opened and printed through the browser, and
 * the CSV exports (spec 6.3). */
export function FinancePage() {
  const { can } = useAuth();
  // Checked before the page mounts, so a user without the permission never asks for a statement.
  return can("rent.statements") ? <FinanceContent /> : <Forbidden />;
}

function FinanceContent() {
  const { can } = useAuth();
  const today = londonTodayIso();
  const [landlord, setLandlord] = useState("");
  const [from, setFrom] = useState(monthStart(today));
  const [to, setTo] = useState(today);
  const landlords = useLandlords(true);
  const problems = periodProblems(from, to, today);
  const valid = Object.keys(problems).length === 0;
  const statement = useStatement(landlord, from, to, valid);
  useEffect(() => {
    if (!landlord && landlords.data && landlords.data.length > 0) setLandlord(landlords.data[0].user_id);
  }, [landlord, landlords.data]);
  return (
    <div className="space-y-4">
      <PageHeader title="Finance" subtitle="Landlord statements and exports, as recorded. The app never takes, holds or sends money." />
      {landlords.isPending ? (
        <Spinner />
      ) : landlords.isError ? (
        <div className="space-y-2">
          <p role="alert" className="text-sm text-body">{errorText(landlords.error, "Couldn't load the landlords.")}</p>
          <Button variant="secondary" onClick={() => void landlords.refetch()}>
            Retry
          </Button>
        </div>
      ) : landlords.data.length === 0 ? (
        <EmptyState title="No landlords yet" text="Statements appear once a landlord is linked to a property." />
      ) : (
        <>
          <Card title="Statement" className="print:hidden">
            <div className="grid gap-3 sm:grid-cols-3 print:hidden">
              {can("rent.manage") && (
                <SelectField
                  label="Landlord"
                  name="landlord"
                  value={landlord}
                  onChange={setLandlord}
                  options={landlords.data.map((l) => ({ value: l.user_id, label: `${l.name} (${l.properties} ${l.properties === 1 ? "property" : "properties"})` }))}
                />
              )}
              <DateField label="From" name="from" value={from} onChange={setFrom} max={today} error={problems.from} />
              <DateField label="To" name="to" value={to} onChange={setTo} max={today} error={problems.to} />
            </div>
          </Card>
          {!valid ? null : statement.isPending ? (
            <Spinner />
          ) : statement.isError ? (
            <div className="space-y-2">
              <p role="alert" className="text-sm text-body">{errorText(statement.error, "Couldn't load the statement.")}</p>
              <Button variant="secondary" onClick={() => void statement.refetch()}>
                Retry
              </Button>
            </div>
          ) : (
            <StatementWithDownload s={statement.data} today={today} landlord={landlord} from={from} to={to} />
          )}
          <ExportsCard />
        </>
      )}
    </div>
  );
}
