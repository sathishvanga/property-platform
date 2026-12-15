import { useState } from "react";
import { formatDate } from "@/lib/format";
import { REPORT_REASON_LABELS, label } from "@/lib/labels";
import { Badge, Button, Card, EmptyState, LinkRow, LoadError, PageHeader, Spinner } from "@/ui";
import { useReportGroups, type ReportGroup } from "./queries";

function reasons(group: ReportGroup): string {
  return Object.entries(group.reasons)
    .map(([reason, count]) => `${label(REPORT_REASON_LABELS, reason)} (${count})`)
    .join(", ");
}

function state(group: ReportGroup) {
  if (!group.on_marketplace) return <Badge tone="gray">No longer on the marketplace</Badge>;
  if (group.hidden) return <Badge tone="red">Taken down</Badge>;
  return <Badge tone="amber">Live</Badge>;
}

/** Open reports grouped by listing, newest report first (spec 7.3). */
export function ReportsQueue() {
  const [page, setPage] = useState(1);
  const groups = useReportGroups(page);
  if (groups.isPending) return <Spinner />;
  if (groups.isError) return <LoadError error={groups.error} thing="reports" onRetry={() => void groups.refetch()} />;
  const { items, total_pages } = groups.data;
  return (
    <div className="space-y-4">
      <PageHeader title="Reports" subtitle="Open reports about marketplace listings" />
      {items.length === 0 ? (
        <EmptyState title="No open reports" text="Reports people send about listings appear here." />
      ) : (
        <Card>
          <ul className="divide-y divide-line">
            {items.map((g) => (
              <li key={g.slug}>
                <LinkRow
                  to={`/operator/listings/${g.slug}`}
                  icon="alert"
                  title={g.headline ?? g.slug}
                  lines={[`${g.open_reports} open ${g.open_reports === 1 ? "report" : "reports"}: ${reasons(g)}`, `Latest ${formatDate(g.latest_report_at)}${g.town ? ` · ${g.town}` : ""}`]}
                  badge={state(g)}
                />
              </li>
            ))}
          </ul>
        </Card>
      )}
      {total_pages > 1 && (
        <div className="flex items-center gap-3">
          <Button variant="secondary" disabled={page <= 1} onClick={() => setPage((p) => p - 1)}>Previous</Button>
          <span className="text-sm text-body">{`Page ${page} of ${total_pages}`}</span>
          <Button variant="secondary" disabled={page >= total_pages} onClick={() => setPage((p) => p + 1)}>Next</Button>
        </div>
      )}
    </div>
  );
}
