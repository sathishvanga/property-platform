import { Navigate, useSearchParams } from "react-router-dom";
import { api } from "@/api/client";
import type { components } from "@/api/schema";
import { unwrap } from "@/api/errors";
import { useAuth } from "@/auth/AuthProvider";
import { useSelfManaged } from "@/auth/workspace";
import { Icon } from "@/layout/Icon";
import { roleGroup } from "@/layout/nav";
import { formatDate } from "@/lib/format";
import { useCursorList } from "@/lib/useCursorList";
import { EmptyState, FilterBar, PageHeader, RecordList, SelectField, StatusBadge } from "@/ui";
import { Forbidden } from "../Forbidden";
import { usePropertyOptions } from "../properties/queries";

type ApplicationListItem = components["schemas"]["ApplicationListItem"];
type Status = NonNullable<ApplicationListItem["status"]>;

const STATUS_OPTIONS = [
  { value: "", label: "All statuses" },
  { value: "submitted", label: "Awaiting review" },
  { value: "under_review", label: "Under review" },
  { value: "approved", label: "Approved" },
  { value: "rejected", label: "Rejected" },
  { value: "withdrawn", label: "Withdrawn" },
];

export function ApplicationsList() {
  const { can, role } = useAuth();
  const group = roleGroup(role);
  if (group === "applicant") return <Navigate to="/my-applications" replace />;
  if (!can("applications.view")) return <Forbidden />;
  return <ApplicationsListBody landlordView={group === "landlord"} ownerView={group === "owner"} />;
}

function ApplicationsListBody({ landlordView, ownerView }: { landlordView: boolean; ownerView: boolean }) {
  const [params, setParams] = useSearchParams();
  // Co-owners are landlords in a self-managed workspace: they decide too, and never see "agency".
  const selfManaged = useSelfManaged();
  const decidesAll = ownerView || selfManaged;
  const propertyId = params.get("property_id") ?? "";
  const status = params.get("status") ?? "";
  const properties = usePropertyOptions();

  const setFilter = (key: "property_id" | "status", value: string) => {
    const next = new URLSearchParams(params);
    if (value) next.set(key, value);
    else next.delete(key);
    setParams(next, { replace: true });
  };

  const list = useCursorList<ApplicationListItem>(["applications", { propertyId, status }], async (cursor) =>
    unwrap(
      await api.GET("/api/v1/applications", {
        params: {
          query: {
            property_id: propertyId || undefined,
            status: (status || undefined) as Status | undefined,
            cursor: cursor ?? undefined,
            limit: 25,
          },
        },
      }),
    ),
  );

  const known = properties.data ?? [];
  // An archived property, or one past the first 100, is missing from the options: name it from the rows instead.
  const extra = propertyId && !known.some((o) => o.value === propertyId) ? [{ value: propertyId, label: list.items[0]?.property_address ?? "Selected property" }] : [];
  const propertyOptions = [{ value: "", label: "All properties" }, ...extra, ...known];
  const selected = propertyOptions.find((o) => o.value === propertyId);

  return (
    <div className="space-y-4">
      <PageHeader title="Applications" subtitle={selected?.label ?? "All properties"}>
        <FilterBar active={(propertyId ? 1 : 0) + (status ? 1 : 0)}>
          <SelectField label="Property" name="property_id" value={propertyId} onChange={(v) => setFilter("property_id", v)} options={propertyOptions} />
          <SelectField label="Status" name="status" value={status} onChange={(v) => setFilter("status", v)} options={STATUS_OPTIONS} />
        </FilterBar>
      </PageHeader>
      <RecordList
        list={list}
        things="applications"
        head={["Applicant", "Home", "Applied", "Status"]}
        row={(a) => ({
          to: `/applications/${a.id}`,
          title: a.lead_name,
          cells: [a.property_address, `Applied ${formatDate(a.created_at)}`],
          badge: <StatusBadge status={a.status} />,
        })}
        empty={
          propertyId || status ? (
            <EmptyState title="No applications match your filters" text="Choose another property or status to see more." />
          ) : (
            <EmptyState title="No applications yet" text="Applications appear here when people apply through a published listing." />
          )
        }
      />
      <aside className="flex gap-3 rounded-card bg-surface p-4">
        <Icon name="shield" className="h-5 w-5 shrink-0 text-muted" />
        <div>
          <p className="text-sm font-semibold text-muted">Approval authority</p>
          <p className="text-sm text-navy">
            {decidesAll
              ? "You decide every application for your properties."
              : landlordView
                ? "You decide applications for your properties unless you have let the agency decide."
                : "Agency approval applies only where the landlord has delegated it."}
          </p>
        </div>
      </aside>
    </div>
  );
}
