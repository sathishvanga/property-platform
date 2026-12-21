import { api } from "@/api/client";
import type { components } from "@/api/schema";
import { errorText, unwrap } from "@/api/errors";
import { useAuth } from "@/auth/AuthProvider";
import { formatDate, formatRent } from "@/lib/format";
import { useCursorList } from "@/lib/useCursorList";
import { Button, Card, EmptyState, LinkRow, LoadError, PageHeader, Spinner, StatusBadge } from "@/ui";
import { Forbidden } from "../Forbidden";
import { endsOnText, termText } from "./queries";

type TenancyListItem = components["schemas"]["TenancyListItem"];

export function TenanciesList() {
  const { can } = useAuth();
  if (!can("tenancies.manage")) return <Forbidden />;
  return <TenanciesListBody />;
}

function TenanciesListBody() {
  const list = useCursorList<TenancyListItem>(["tenancies", "all"], async (cursor) =>
    unwrap(await api.GET("/api/v1/tenancies", { params: { query: { cursor: cursor ?? undefined, limit: 25 } } })),
  );
  return (
    <div className="space-y-4">
      <PageHeader title="Tenancies" />
      {list.isLoading ? (
        <Spinner />
      ) : list.error && list.items.length === 0 ? (
        <LoadError error={list.error} thing="list of tenancies" onRetry={list.refetch} />
      ) : list.items.length === 0 ? (
        <EmptyState title="No tenancies yet" text="Approving an application creates a draft tenancy. You can also create one from a property's page." />
      ) : (
        <Card className="p-2 md:p-3">
          <ul className="divide-y divide-surface">
            {list.items.map((t) => (
              <li key={t.id}>
                <LinkRow
                  to={`/tenancies/${t.id}`}
                  icon="file"
                  title={t.property_address}
                  lines={[t.lead_tenant_name ?? "No lead tenant yet", termText(t, formatDate), endsOnText(t, formatDate), formatRent(t.rent_pence, t.rent_frequency)].filter((line): line is string => line !== null)}
                  badge={<StatusBadge status={t.status} />}
                />
              </li>
            ))}
          </ul>
          {list.error != null && (
            <p role="alert" className="mt-3 text-sm font-semibold text-red-700">
              Couldn't load more tenancies. {errorText(list.error, "Please try again.")}
            </p>
          )}
          {list.hasMore && (
            <Button variant="secondary" className="mt-3 w-full" loading={list.isLoadingMore} onClick={list.loadMore}>
              Load more
            </Button>
          )}
        </Card>
      )}
    </div>
  );
}
