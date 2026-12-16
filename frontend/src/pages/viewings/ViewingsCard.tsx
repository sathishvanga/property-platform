import { useQuery } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import { api } from "@/api/client";
import { errorText, unwrap } from "@/api/errors";
import { useAuth } from "@/auth/AuthProvider";
import { Card, LinkRow } from "@/ui";
import { ViewingStatus } from "./labels";
import { viewingLines } from "./ViewingsList";

/** Open and recent viewings of a property's listings, on the property page (read only for landlords). */
export function ViewingsCard({ propertyId }: { propertyId: string }) {
  const { can } = useAuth();
  const query = useQuery({
    queryKey: ["viewings", { propertyId }],
    queryFn: async () => unwrap(await api.GET("/api/v1/viewings", { params: { query: { property_id: propertyId, limit: 5 } } })),
  });
  return (
    <Card title="Viewings">
      {query.isPending ? (
        <p className="text-sm text-body">Loading viewings</p>
      ) : query.isError ? (
        <p className="text-sm text-body">{errorText(query.error, "Couldn't load viewings.")}</p>
      ) : query.data.items.length === 0 ? (
        <p className="text-sm text-body">No viewings yet. Requests appear here when people ask to view the listing.</p>
      ) : (
        <ul className="divide-y divide-surface">
          {query.data.items.map((v) => (
            <li key={v.id}>
              <LinkRow
                to={`/viewings/${v.id}`}
                icon="clip"
                title={v.requester_name}
                lines={viewingLines(v).slice(1)}
                badge={<ViewingStatus status={v.status} audience="staff" confirmed={v.applicant_confirmed} outcomeNeeded={v.outcome_needed} />}
              />
            </li>
          ))}
        </ul>
      )}
      {can("viewings.manage") && (
        <Link to="/viewings" className="mt-3 inline-flex h-11 items-center text-sm font-semibold text-primary">View all viewings</Link>
      )}
    </Card>
  );
}
