import { useQuery } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import { api } from "@/api/client";
import { errorText, unwrap } from "@/api/errors";
import { Card } from "@/ui";
import { IssueRow } from "./IssuesList";
import { ISSUES_KEY } from "./queries";

type Scope = { tenancyId: string } | { propertyId: string };

/** Issues of a tenancy or a property on its page, open ones first (the issue history, spec 8a,
 * section 4). `action` is the "Report an issue" or "Record an issue" link, when the person may use it. */
export function IssuesCard({ scope, action, showPriority = true }: { scope: Scope; action?: { label: string; to: string }; showPriority?: boolean }) {
  const filter = "tenancyId" in scope ? { tenancy_id: scope.tenancyId } : { property_id: scope.propertyId };
  const query = useQuery({
    queryKey: [...ISSUES_KEY, "card", filter],
    queryFn: async () => {
      const page = unwrap(await api.GET("/api/v1/issues", { params: { query: { ...filter, open: false, limit: 10 } } }));
      const open = page.items.filter((i) => i.status !== "resolved");
      return [...open, ...page.items.filter((i) => i.status === "resolved")];
    },
  });
  return (
    <Card title="Issues">
      {query.isPending ? (
        <p className="text-sm text-body">Loading issues</p>
      ) : query.isError ? (
        <p className="text-sm text-body">{errorText(query.error, "Couldn't load issues.")}</p>
      ) : query.data.length === 0 ? (
        <p className="text-sm text-body">No issues reported.</p>
      ) : (
        <ul className="divide-y divide-surface">
          {query.data.map((i) => (
            <li key={i.id}>
              <IssueRow issue={i} showPriority={showPriority} />
            </li>
          ))}
        </ul>
      )}
      <div className="mt-3 flex flex-wrap items-center gap-3">
        {action && (
          <Link to={action.to} className="inline-flex h-11 items-center rounded-xl border border-line px-4 text-sm font-semibold text-navy hover:bg-surface">
            {action.label}
          </Link>
        )}
        <Link to="/issues" className="inline-flex h-11 items-center text-sm font-semibold text-primary">View all issues</Link>
      </div>
    </Card>
  );
}
