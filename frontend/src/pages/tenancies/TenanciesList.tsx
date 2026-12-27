import { useState } from "react";
import { api } from "@/api/client";
import type { components } from "@/api/schema";
import { unwrap } from "@/api/errors";
import { useAuth } from "@/auth/AuthProvider";
import { formatDate, formatRent } from "@/lib/format";
import { useCursorList } from "@/lib/useCursorList";
import { Badge, EmptyState, FilterBar, PageHeader, RecordList, SelectField, StatusBadge } from "@/ui";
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
      <PageHeader title="Tenancies">
        <FilterBar active={show === "current" ? 0 : 1}>
          <SelectField label="Show" name="show" value={show} onChange={setShow} options={SHOW_OPTIONS} />
        </FilterBar>
      </PageHeader>
      <RecordList
        list={list}
        things="tenancies"
        head={["Home", "Lead tenant", "Term", "Rent", "Status"]}
        row={(t) => ({
          to: `/tenancies/${t.id}`,
          title: t.property_address,
          cells: [
            t.lead_tenant_name ?? "No lead tenant yet",
            [termText(t, formatDate), endsOnText(t, formatDate)].filter(Boolean).join(" · "),
            formatRent(t.rent_pence, t.rent_frequency),
          ],
          badge: t.archived ? <Badge tone="gray">Archived</Badge> : <StatusBadge status={t.status} />,
        })}
        empty={
          show === "archived" ? (
            <EmptyState title="No archived tenancies" text="An ended tenancy is archived by hand, or automatically some months after its last day." />
          ) : (
            <EmptyState title="No tenancies yet" text="Approving an application creates a draft tenancy. You can also create one from a property's page." />
          )
        }
      />
      {can("move_out.manage") && <RenewalSettingsCard />}
    </div>
  );
}
