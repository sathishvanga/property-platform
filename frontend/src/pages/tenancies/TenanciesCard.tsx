import { useQuery } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import { api } from "@/api/client";
import type { components } from "@/api/schema";
import { unwrap } from "@/api/errors";
import { useAuth } from "@/auth/AuthProvider";
import { formatDate, formatRent } from "@/lib/format";
import { Card, StatusBadge } from "@/ui";
import { termText } from "./queries";

type PropertyOut = components["schemas"]["PropertyOut"];

export function TenanciesCard({ property }: { property: PropertyOut }) {
  const { can } = useAuth();
  const canManage = can("tenancies.manage");
  const list = useQuery({
    queryKey: ["tenancies", { property_id: property.id }],
    queryFn: async () =>
      unwrap(await api.GET("/api/v1/tenancies", { params: { query: { property_id: property.id, limit: 25 } } })).items,
  });
  return (
    <Card title="Tenancies">
      {list.isPending ? (
        <p className="text-sm text-body">Loading tenancies</p>
      ) : (list.data ?? []).length === 0 ? (
        <p className="text-sm text-body">No tenancies yet.</p>
      ) : (
        <ul className="divide-y divide-surface">
          {(list.data ?? []).map((t) => {
            const body = (
              <>
                <span className="min-w-0 flex-1">
                  <span className="block truncate text-sm font-semibold text-navy">{t.lead_tenant_name ?? "No lead tenant yet"}</span>
                  <span className="block text-xs text-body">{termText(t, formatDate)}</span>
                  <span className="block text-xs text-body">{formatRent(t.rent_pence, t.rent_frequency)}</span>
                </span>
                <StatusBadge status={t.status} />
              </>
            );
            return (
              <li key={t.id}>
                {canManage ? (
                  <Link to={`/tenancies/${t.id}`} className="flex items-center gap-3 py-2.5 hover:bg-surface">{body}</Link>
                ) : (
                  <div className="flex items-center gap-3 py-2.5">{body}</div>
                )}
              </li>
            );
          })}
        </ul>
      )}
      {canManage && !property.archived_at && (
        <Link to={`/tenancies/new?property=${property.id}`} className="mt-3 inline-flex h-11 items-center text-sm font-semibold text-primary">
          Create tenancy
        </Link>
      )}
    </Card>
  );
}
