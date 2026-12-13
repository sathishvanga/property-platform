import { Navigate, useSearchParams } from "react-router-dom";
import { api } from "@/api/client";
import type { components } from "@/api/schema";
import { errorText, unwrap } from "@/api/errors";
import { useAuth } from "@/auth/AuthProvider";
import { useSelfManaged } from "@/auth/workspace";
import { Icon } from "@/layout/Icon";
import { roleGroup } from "@/layout/nav";
import { formatDate } from "@/lib/format";
import { useCursorList } from "@/lib/useCursorList";
import { Button, Card, EmptyState, LinkRow, PageHeader, SelectField, Spinner, StatusBadge } from "@/ui";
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
      <PageHeader title="Applications" subtitle={selected?.label ?? "All properties"} />
      <div className="grid gap-3 md:grid-cols-2">
        <SelectField label="Property" name="property_id" value={propertyId} onChange={(v) => setFilter("property_id", v)} options={propertyOptions} />
        <SelectField label="Status" name="status" value={status} onChange={(v) => setFilter("status", v)} options={STATUS_OPTIONS} />
      </div>
      <h2 className="text-base font-semibold text-navy">Tenant applications</h2>
      {list.isLoading ? (
        <Spinner />
      ) : list.error && list.items.length === 0 ? (
        <EmptyState title="Couldn't load applications" text={errorText(list.error, "Please try again.")} />
      ) : list.items.length === 0 ? (
        <EmptyState title="No applications yet" text="Applications appear here when people apply through a published listing." />
      ) : (
        <Card className="p-2 md:p-3">
          <ul className="divide-y divide-surface">
            {list.items.map((a) => (
              <li key={a.id}>
                <LinkRow
                  to={`/applications/${a.id}`}
                  icon="user"
                  title={a.lead_name}
                  lines={[a.property_address, `Applied ${formatDate(a.created_at)}`]}
                  badge={<StatusBadge status={a.status} />}
                />
              </li>
            ))}
          </ul>
          {list.error != null && (
            <p role="alert" className="mt-3 text-sm font-semibold text-red-700">
              Couldn't load more applications. {errorText(list.error, "Please try again.")}
            </p>
          )}
          {list.hasMore && (
            <Button variant="secondary" className="mt-3 w-full" loading={list.isLoadingMore} onClick={list.loadMore}>
              Load more
            </Button>
          )}
        </Card>
      )}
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
