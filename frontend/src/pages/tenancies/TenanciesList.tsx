import { useState } from "react";
import { api } from "@/api/client";
import type { components } from "@/api/schema";
import { errorText, unwrap } from "@/api/errors";
import { useAuth } from "@/auth/AuthProvider";
import { formatDate, formatRent } from "@/lib/format";
import { useCursorList } from "@/lib/useCursorList";
import { Badge, Button, Card, EmptyState, LinkRow, LoadError, PageHeader, SelectField, Spinner, StatusBadge } from "@/ui";
import { Forbidden } from "../Forbidden";
import { RenewalSettingsCard } from "../move-out/RenewalSettings";
import { endsOnText, termText } from "./queries";

type TenancyListItem = components["schemas"]["TenancyListItem"];

export function TenanciesList() {
  const { can } = useAuth();
  if (!can("tenancies.manage")) return <Forbidden />;
  return <TenanciesListBody />;
}

/** Spec 9, section 6: Current, Archived, All. "Current" is every tenancy not archived. */
const SHOW_OPTIONS = [
  { value: "current", label: "Current" },
  { value: "archived", label: "Archived" },
  { value: "all", label: "All" },
];

function TenanciesListBody() {
  const { can } = useAuth();
  const [show, setShow] = useState("current");
  const archived = show === "all" ? undefined : show === "archived";
  const list = useCursorList<TenancyListItem>(["tenancies", "all", show], async (cursor) =>
    unwrap(await api.GET("/api/v1/tenancies", { params: { query: { cursor: cursor ?? undefined, limit: 25, archived } } })),
  );
  return (
    <div className="space-y-4">
      <PageHeader title="Tenancies" />
      <div className="md:max-w-xs">
        <SelectField label="Show" name="show" value={show} onChange={setShow} options={SHOW_OPTIONS} />
      </div>
      {list.isLoading ? (
        <Spinner />
      ) : list.error && list.items.length === 0 ? (
        <LoadError error={list.error} thing="list of tenancies" onRetry={list.refetch} />
      ) : list.items.length === 0 ? (
        show === "archived" ? (
          <EmptyState title="No archived tenancies" text="An ended tenancy is archived by hand, or automatically some months after its last day." />
        ) : (
          <EmptyState title="No tenancies yet" text="Approving an application creates a draft tenancy. You can also create one from a property's page." />
        )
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
                  badge={t.archived ? <Badge tone="gray">Archived</Badge> : <StatusBadge status={t.status} />}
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
      {can("move_out.manage") && <RenewalSettingsCard />}
    </div>
  );
}
