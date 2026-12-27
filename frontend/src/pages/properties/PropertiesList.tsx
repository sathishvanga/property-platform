import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { api } from "@/api/client";
import type { components } from "@/api/schema";
import { unwrap } from "@/api/errors";
import { useAuth } from "@/auth/AuthProvider";
import { useSelfManaged } from "@/auth/workspace";
import { roleGroup } from "@/layout/nav";
import { formatRent } from "@/lib/format";
import { useCursorList } from "@/lib/useCursorList";
import { CheckboxField, EmptyState, FilterBar, PageHeader, RecordList, SearchBox, SelectField } from "@/ui";
import { Forbidden } from "../Forbidden";
import { OccupancyBadge } from "./OccupancyBadge";

type PropertyListItem = components["schemas"]["PropertyListItem"];
type Occupancy = "" | "occupied" | "vacant";

const OCCUPANCY_OPTIONS = [
  { value: "", label: "All" },
  { value: "occupied", label: "Occupied" },
  { value: "vacant", label: "Vacant" },
];

function useDebounced<T>(value: T, ms = 300): T {
  const [debounced, setDebounced] = useState(value);
  useEffect(() => {
    const timer = window.setTimeout(() => setDebounced(value), ms);
    return () => window.clearTimeout(timer);
  }, [value, ms]);
  return debounced;
}

export function rentLine(p: PropertyListItem): string {
  if (p.rent_pence == null || !p.rent_frequency) return "No tenant";
  return `${formatRent(p.rent_pence, p.rent_frequency)} · ${p.lead_tenant_name ?? "No tenant"}`;
}

export function PropertiesList() {
  const { can, canAny, role } = useAuth();
  if (!can("properties.view")) return <Forbidden />;
  return (
    <PropertiesListBody
      landlordView={roleGroup(role) === "landlord"}
      canAdd={canAny("properties.manage", "properties.manage_own")}
      canManage={can("properties.manage")}
    />
  );
}

function PropertiesListBody({ landlordView, canAdd, canManage }: { landlordView: boolean; canAdd: boolean; canManage: boolean }) {
  const selfManaged = useSelfManaged();
  const [search, setSearch] = useState("");
  const q = useDebounced(search.trim());
  const [occupancy, setOccupancy] = useState<Occupancy>("");
  const [archivedOnly, setArchivedOnly] = useState(false);

  const filtered = q !== "" || occupancy !== "" || archivedOnly;

  const list = useCursorList<PropertyListItem>(["properties", { q, occupancy, archivedOnly }], async (cursor) =>
    unwrap(
      await api.GET("/api/v1/properties", {
        params: {
          query: {
            q: q || undefined,
            occupancy: occupancy || undefined,
            archived: archivedOnly ? true : undefined,
            cursor: cursor ?? undefined,
            limit: 25,
          },
        },
      }),
    ),
  );

  return (
    <div className="space-y-4">
      <PageHeader
        title={landlordView ? "My properties" : "Properties"}
        subtitle={list.isLoading || list.error ? undefined : `${list.items.length} shown${list.hasMore ? ", more below" : ""}`}
        actions={
          canAdd ? (
            <Link to="/properties/new" className="inline-flex h-11 items-center justify-center rounded-xl bg-primary px-4 text-sm font-semibold text-white hover:bg-primary-dark md:w-auto">
              Add property
            </Link>
          ) : undefined
        }
      >
        <FilterBar search={<SearchBox label="Search properties" value={search} onChange={setSearch} />} active={(occupancy ? 1 : 0) + (archivedOnly ? 1 : 0)}>
          <SelectField label="Occupancy" name="occupancy" value={occupancy} onChange={(v) => setOccupancy(v as Occupancy)} options={OCCUPANCY_OPTIONS} />
          {canManage && <CheckboxField label="Show archived only" name="archived" checked={archivedOnly} onChange={setArchivedOnly} />}
        </FilterBar>
      </PageHeader>
      <RecordList
        list={list}
        things="properties"
        head={["Address", "Town", "Rent and tenant", "Status"]}
        row={(p) => ({
          to: `/properties/${p.id}`,
          title: p.address_line1,
          cells: [`${p.town} ${p.postcode}`, rentLine(p)],
          badge: <OccupancyBadge occupancy={p.occupancy} letFrom={p.let_from} archived={p.archived_at !== null} />,
        })}
        empty={
          filtered ? (
          <EmptyState title="No properties match your filters" text="Try a different search or clear the filters." />
        ) : (
          <EmptyState
            title="No properties yet"
            text={canAdd ? "Add your first property to start letting it." : selfManaged ? "Properties you own will appear here once they are added." : "Properties you own will appear here once your agency adds them."}
          />
        )
        }
      />
    </div>
  );
}
