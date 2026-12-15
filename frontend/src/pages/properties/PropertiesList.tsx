import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { api } from "@/api/client";
import type { components } from "@/api/schema";
import { errorText, unwrap } from "@/api/errors";
import { useAuth } from "@/auth/AuthProvider";
import { useSelfManaged } from "@/auth/workspace";
import { Icon } from "@/layout/Icon";
import { roleGroup } from "@/layout/nav";
import { formatRent } from "@/lib/format";
import { useCursorList } from "@/lib/useCursorList";
import { Button, Card, CheckboxField, EmptyState, LinkRow, PageHeader, SelectField, Spinner, StatusBadge } from "@/ui";
import { Forbidden } from "../Forbidden";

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
        subtitle={list.isLoading ? undefined : `${list.items.length} shown`}
        actions={
          canAdd ? (
            <Link to="/properties/new" className="inline-flex h-11 w-full items-center justify-center rounded-xl bg-primary px-4 text-sm font-semibold text-white hover:bg-primary-dark md:w-auto">
              Add property
            </Link>
          ) : undefined
        }
      />
      <div className="grid gap-3 md:grid-cols-[1fr_200px] md:items-end">
        <div>
          <label htmlFor="property-search" className="sr-only">Search properties</label>
          <div className="relative">
            <Icon name="search" className="pointer-events-none absolute left-3 top-3 h-5 w-5 text-body" />
            <input
              id="property-search"
              type="search"
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              placeholder="Search properties"
              className="h-11 w-full rounded-xl border border-line bg-white pl-10 pr-3 text-sm text-navy focus:outline-none focus:ring-2 focus:ring-primary/40"
            />
          </div>
        </div>
        <SelectField label="Occupancy" name="occupancy" value={occupancy} onChange={(v) => setOccupancy(v as Occupancy)} options={OCCUPANCY_OPTIONS} />
      </div>
      {canManage && <CheckboxField label="Show archived only" name="archived" checked={archivedOnly} onChange={setArchivedOnly} />}
      {list.isLoading ? (
        <Spinner />
      ) : list.error && list.items.length === 0 ? (
        <EmptyState title="Couldn't load properties" text={errorText(list.error, "Please try again.")} />
      ) : list.items.length === 0 ? (
        filtered ? (
          <EmptyState title="No properties match your filters" text="Try a different search or clear the filters." />
        ) : (
          <EmptyState
            title="No properties yet"
            text={canAdd ? "Add your first property to start letting it." : selfManaged ? "Properties you own will appear here once they are added." : "Properties you own will appear here once your agency adds them."}
          />
        )
      ) : (
        <Card className="p-2 md:p-3">
          <ul className="divide-y divide-surface">
            {list.items.map((p) => (
              <li key={p.id}>
                <LinkRow
                  to={`/properties/${p.id}`}
                  icon="building"
                  title={p.address_line1}
                  lines={[`${p.town} ${p.postcode}`, rentLine(p)]}
                  badge={<StatusBadge status={p.archived_at ? "archived" : p.occupancy} />}
                />
              </li>
            ))}
          </ul>
          {list.error != null && (
            <p role="alert" className="mt-3 text-sm font-semibold text-red-700">
              Couldn't load more properties. {errorText(list.error, "Please try again.")}
            </p>
          )}
          {list.hasMore && (
            <Button variant="secondary" className="mt-3 w-full" loading={list.isLoadingMore} onClick={list.loadMore}>
              {list.error ? "Try again" : "Load more"}
            </Button>
          )}
        </Card>
      )}
    </div>
  );
}
