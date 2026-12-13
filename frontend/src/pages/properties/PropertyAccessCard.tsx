import { useQuery } from "@tanstack/react-query";
import { api } from "@/api/client";
import { isNotFound, unwrap } from "@/api/errors";
import { ROLE_LABELS } from "@/layout/nav";
import { formatDate } from "@/lib/format";
import { Card, KeyValue } from "@/ui";

const TITLE = "Who can access this property";

export function usePropertyAccess(propertyId: string) {
  return useQuery({
    queryKey: ["property", propertyId, "access"],
    queryFn: async () =>
      unwrap(await api.GET("/api/v1/properties/{property_id}/access", { params: { path: { property_id: propertyId } } })),
    // A 404 means "not shown to you" (overview contract), so do not retry it.
    retry: (count, error) => !isNotFound(error) && count < 1,
  });
}

/** For a landlord in an agency workspace: the managing agency and the people there who can open this property. */
export function PropertyAccessCard({ propertyId }: { propertyId: string }) {
  const access = usePropertyAccess(propertyId);
  if (access.isError && isNotFound(access.error)) return null;
  return (
    <Card title={TITLE}>
      {access.isPending ? (
        <p role="status" className="text-sm text-body">Loading who can access this property</p>
      ) : access.isError ? (
        <p role="alert" className="text-sm font-semibold text-red-700">Couldn't load who can access this property. Please try again later.</p>
      ) : (
        <>
          <KeyValue
            rows={[
              { label: "Managed by", value: access.data.agency_name },
              { label: "Managed since", value: formatDate(access.data.managed_since) },
            ]}
          />
          <h3 className="mt-3 text-sm font-semibold text-navy">People at the agency who can open it</h3>
          {access.data.members.length === 0 ? (
            <p className="mt-1 text-sm text-body">No one at the agency can open it at the moment.</p>
          ) : (
            <ul className="mt-1 divide-y divide-surface">
              {access.data.members.map((m, i) => (
                <li key={`${m.full_name}-${m.role}-${i}`} className="flex items-center justify-between gap-3 py-2 text-sm">
                  <span className="min-w-0 truncate font-semibold text-navy">{m.full_name}</span>
                  <span className="shrink-0 text-body">{ROLE_LABELS[m.role] ?? m.role}</span>
                </li>
              ))}
            </ul>
          )}
        </>
      )}
    </Card>
  );
}
