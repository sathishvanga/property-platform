import { Link } from "react-router-dom";
import { api } from "@/api/client";
import type { components } from "@/api/schema";
import { unwrap } from "@/api/errors";
import { useAuth } from "@/auth/AuthProvider";
import { useCursorList } from "@/lib/useCursorList";
import { errorText } from "@/api/errors";
import { formatDate, formatRent } from "@/lib/format";
import { Badge, Button, Card, StatusBadge } from "@/ui";
import { agreementStatus } from "../agreements/labels";
import { endsOnText, termText } from "./queries";

type PropertyOut = components["schemas"]["PropertyOut"];
type TenancyListItem = components["schemas"]["TenancyListItem"];

export function TenanciesCard({ property }: { property: PropertyOut }) {
  const { can } = useAuth();
  const canManage = can("tenancies.manage");
  const list = useCursorList<TenancyListItem>(["tenancies", { property_id: property.id }], async (cursor) =>
    unwrap(await api.GET("/api/v1/tenancies", { params: { query: { property_id: property.id, limit: 25, ...(cursor ? { cursor } : {}) } } })),
  );
  return (
    <Card title="Tenancies">
      {list.error != null && list.items.length === 0 ? (
        <p role="alert" className="text-sm font-semibold text-red-700">{errorText(list.error, "Couldn't load the tenancies. Please try again.")}</p>
      ) : list.isLoading ? (
        <p className="text-sm text-body">Loading tenancies</p>
      ) : list.items.length === 0 ? (
        <p className="text-sm text-body">No tenancies yet.</p>
      ) : (
        <ul className="divide-y divide-surface">
          {list.items.map((t) => {
            const body = (
              <>
                <span className="min-w-0 flex-1">
                  <span className="block truncate text-sm font-semibold text-navy">{t.lead_tenant_name ?? "No lead tenant yet"}</span>
                  <span className="block text-xs text-body">{termText(t, formatDate)}</span>
                  {endsOnText(t, formatDate) && <span className="block text-xs font-semibold text-navy">{endsOnText(t, formatDate)}</span>}
                  <span className="block text-xs text-body">{formatRent(t.rent_pence, t.rent_frequency)}</span>
                  {t.status === "draft" && t.agreement_status && (
                    <span className="mt-1 block">
                      <Badge tone={agreementStatus(t.agreement_status, "staff")[1]}>Agreement: {agreementStatus(t.agreement_status, "staff")[0]}</Badge>
                    </span>
                  )}
                </span>
                {t.archived ? <Badge tone="gray">Archived</Badge> : <StatusBadge status={t.status} />}
              </>
            );
            return (
              <li key={t.id}>
                {canManage || can("agreements.approve") ? (
                  <Link to={`/tenancies/${t.id}`} className="flex items-center gap-3 py-2.5 hover:bg-surface">{body}</Link>
                ) : (
                  <div className="flex items-center gap-3 py-2.5">{body}</div>
                )}
              </li>
            );
          })}
        </ul>
      )}
      {list.hasMore && (
        <Button variant="secondary" className="mt-3 w-full md:w-auto" loading={list.isLoadingMore} onClick={list.loadMore}>Show more</Button>
      )}
      {canManage && !property.archived_at && (
        <Link to={`/tenancies/new?property=${property.id}`} className="mt-3 inline-flex h-11 items-center text-sm font-semibold text-primary">
          Create tenancy
        </Link>
      )}
    </Card>
  );
}
