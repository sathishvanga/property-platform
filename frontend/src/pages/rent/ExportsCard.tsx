import { useMutation } from "@tanstack/react-query";
import { useState } from "react";
import { api } from "@/api/client";
import { unwrap } from "@/api/errors";
import { download, filenameOf, problemMessage } from "@/lib/download";
import { londonTodayIso } from "@/lib/format";
import { Button, Card, DateField, SelectField, useToast } from "@/ui";
import { monthStart, periodProblems } from "./statements";

type Kind = "charges" | "payments" | "arrears";

const KINDS = [
  { value: "charges", label: "Charges (rent due and extra charges)" },
  { value: "payments", label: "Payments received" },
  { value: "arrears", label: "Arrears on a date" },
];

async function fetchExport(kind: Kind, from: string, to: string, on: string) {
  const options = { parseAs: "blob" as const };
  if (kind === "arrears") {
    const r = await api.GET("/api/v1/rent/exports/arrears", { params: { query: { on } }, ...options });
    return { blob: unwrap(r) as unknown as Blob, name: filenameOf(r.response, `rent-arrears-${on}.csv`) };
  }
  if (kind === "charges") {
    const r = await api.GET("/api/v1/rent/exports/charges", { params: { query: { from, to } }, ...options });
    return { blob: unwrap(r) as unknown as Blob, name: filenameOf(r.response, `rent-charges-${from}-to-${to}.csv`) };
  }
  const r = await api.GET("/api/v1/rent/exports/payments", { params: { query: { from, to } }, ...options });
  return { blob: unwrap(r) as unknown as Blob, name: filenameOf(r.response, `rent-payments-${from}-to-${to}.csv`) };
}

/** CSV files of what the caller can already see (spec 6.3): the workspace, or a landlord's own
 * properties. Each download is audited by the server. */
export function ExportsCard() {
  const today = londonTodayIso();
  const [kind, setKind] = useState<Kind>("charges");
  const [from, setFrom] = useState(monthStart(today));
  const [to, setTo] = useState(today);
  const [on, setOn] = useState(today);
  const toast = useToast();
  const run = useMutation({
    networkMode: "always",
    mutationFn: () => fetchExport(kind, from, to, on),
    onSuccess: ({ blob, name }) => {
      download.save(blob, name);
      toast.show("Export downloaded");
    },
  });
  const problems = kind === "arrears" ? (on > today ? { on: "Choose a date on or before today" } : {}) : periodProblems(from, to, today);
  return (
    <Card title="Exports" className="print:hidden">
      <div className="space-y-3">
        <SelectField label="What to export" name="kind" value={kind} onChange={(v) => setKind(v as Kind)} options={KINDS} />
        {kind === "arrears" ? (
          <DateField label="On" name="on" value={on} onChange={setOn} max={today} error={"on" in problems ? problems.on : undefined} />
        ) : (
          <div className="grid gap-3 sm:grid-cols-2">
            <DateField label="From" name="export_from" value={from} onChange={setFrom} max={today} error={"from" in problems ? problems.from : undefined} />
            <DateField label="To" name="export_to" value={to} onChange={setTo} max={today} error={"to" in problems ? problems.to : undefined} />
          </div>
        )}
        <p className="text-xs text-body">Up to 24 months and 50,000 rows. Amounts are in pounds; the file opens in any spreadsheet.</p>
        {run.isError && (
          <p role="alert" className="text-sm font-medium text-red-700">
            {problemMessage(run.error, "Could not make the export")}
          </p>
        )}
        <Button loading={run.isPending} disabled={Object.keys(problems).length > 0} onClick={() => run.mutate()}>
          Download CSV
        </Button>
      </div>
    </Card>
  );
}

/** The statement's own CSV (its landlord and period). */
export function useStatementDownload(landlord: string, from: string, to: string) {
  return useMutation({
    networkMode: "always",
    mutationFn: async () => {
      const r = await api.GET("/api/v1/rent/statements/{landlord_id}/export", {
        params: { path: { landlord_id: landlord }, query: { from, to } },
        parseAs: "blob",
      });
      return { blob: unwrap(r) as unknown as Blob, name: filenameOf(r.response, `landlord-statement-${from}-to-${to}.csv`) };
    },
    onSuccess: ({ blob, name }) => download.save(blob, name),
  });
}
