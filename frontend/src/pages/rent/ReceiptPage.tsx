import { useQuery } from "@tanstack/react-query";
import { useParams } from "react-router-dom";
import { api } from "@/api/client";
import { unwrap } from "@/api/errors";
import { useAuth } from "@/auth/AuthProvider";
import { formatDate, formatDateTime, formatMoney } from "@/lib/format";
import { Badge, Button, Card, KeyValue, LoadError, PageHeader, Spinner } from "@/ui";
import { Forbidden } from "../Forbidden";
import { METHOD_LABELS } from "./labels";
import { RENT_KEY } from "./queries";

/** A printable receipt. A reversed payment keeps its receipt, marked cancelled. */
export function ReceiptPage() {
  const { entryId = "" } = useParams();
  const { can } = useAuth();
  const query = useQuery({
    // Under the rent key, so recording or reversing an entry marks a cached receipt stale.
    queryKey: [...RENT_KEY, "receipt", entryId],
    enabled: can("rent.view"),
    queryFn: async () => unwrap(await api.GET("/api/v1/rent/receipts/{entry_id}", { params: { path: { entry_id: entryId } } })),
  });
  if (!can("rent.view")) return <Forbidden />;
  if (query.isPending) return <Spinner />;
  if (query.isError) return <LoadError error={query.error} thing="receipt" onRetry={() => void query.refetch()} />;
  const r = query.data;
  return (
    <div className="space-y-4">
      <PageHeader
        back={`/tenancies/${r.tenancy_id}/rent`}
        title={`Receipt ${r.number}`}
        subtitle={r.workspace_name}
        actions={
          <Button variant="secondary" className="print:hidden" onClick={() => window.print()}>
            Print
          </Button>
        }
      />
      {r.cancelled && (
        <p role="note">
          <Badge tone="red">Cancelled{r.cancelled_at ? ` ${formatDateTime(r.cancelled_at)}` : ""}</Badge>
        </p>
      )}
      <Card title="Payment received">
        <KeyValue
          rows={[
            { label: "Amount", value: formatMoney(r.amount_pence) },
            { label: "Date received", value: formatDate(r.received_on) },
            { label: "How it was paid", value: METHOD_LABELS[r.method] },
            ...(r.reference ? [{ label: "Reference", value: r.reference }] : []),
            { label: "Property", value: r.property_address },
            { label: "Tenants", value: r.tenant_names.join(", ") || "-" },
            { label: "Recorded by", value: `${r.recorded_by}, ${formatDateTime(r.recorded_at)}` },
          ]}
        />
      </Card>
      <p className="text-xs text-body">This receipt records a payment. The app does not take or hold money.</p>
    </div>
  );
}
