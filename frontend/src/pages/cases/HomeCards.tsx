import { useQuery } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import { api } from "@/api/client";
import { errorText, unwrap } from "@/api/errors";
import { useAuth } from "@/auth/AuthProvider";
import { useSelfManaged } from "@/auth/workspace";
import { Card } from "@/ui";
import { ComplaintRow } from "../complaints/ComplaintsList";
import { COMPLAINTS_KEY } from "../complaints/queries";
import { IssueRow } from "../issues/IssuesList";
import { ISSUES_KEY } from "../issues/queries";
import { ISSUE_STATUSES, PRIORITIES, complaintCategories } from "./labels";

const MORE = "inline-flex h-11 items-center text-sm font-semibold text-primary";

function Counts({ label, counts, names }: { label: string; counts: Record<string, number>; names: Record<string, string> }) {
  const rows = Object.keys(names).filter((k) => (counts[k] ?? 0) > 0);
  return (
    <div>
      <h3 className="text-sm font-semibold text-body">{label}</h3>
      {rows.length === 0 ? (
        <p className="text-sm text-body">None</p>
      ) : (
        <ul aria-label={label} className="text-sm text-navy">
          {rows.map((k) => (
            <li key={k}>{`${names[k]}: ${counts[k]}`}</li>
          ))}
        </ul>
      )}
    </div>
  );
}

/** "Open issues" for the managing side and landlords: counts by status and priority. */
export function OpenIssuesCard() {
  const summary = useQuery({
    queryKey: [...ISSUES_KEY, "summary"],
    queryFn: async () => unwrap(await api.GET("/api/v1/issues/summary")),
  });
  const total = Object.values(summary.data?.open_by_status ?? {}).reduce((n, count) => n + count, 0);
  if (summary.data && total === 0) return null;
  const statuses = Object.fromEntries(Object.entries(ISSUE_STATUSES).map(([k, [t]]) => [k, t]));
  return (
    <Card title="Open issues">
      {summary.isPending ? (
        <p className="text-sm text-body">Loading issues</p>
      ) : summary.isError ? (
        <p className="text-sm text-body">{errorText(summary.error, "Couldn't load issues.")}</p>
      ) : (
        <div className="grid gap-3 sm:grid-cols-2">
          <Counts label="By status" counts={summary.data.open_by_status} names={statuses} />
          <Counts label="By priority" counts={summary.data.open_by_priority} names={PRIORITIES} />
          {!!summary.data.unassigned && <p className="text-sm font-semibold text-navy">{`Unassigned: ${summary.data.unassigned}`}</p>}
        </div>
      )}
      <Link to="/issues" className={MORE}>View issues</Link>
    </Card>
  );
}

/** "Open complaints": open and overdue, plus escalated for the managing side. */
export function OpenComplaintsCard() {
  const { can } = useAuth();
  const summary = useQuery({
    queryKey: [...COMPLAINTS_KEY, "summary"],
    queryFn: async () => unwrap(await api.GET("/api/v1/complaints/summary")),
  });
  if (summary.data && summary.data.open === 0) return null;
  return (
    <Card title="Open complaints">
      {summary.isPending ? (
        <p className="text-sm text-body">Loading complaints</p>
      ) : summary.isError ? (
        <p className="text-sm text-body">{errorText(summary.error, "Couldn't load complaints.")}</p>
      ) : (
        <ul aria-label="Complaint counts" className="text-sm text-navy">
          <li>{`Open: ${summary.data.open}`}</li>
          {summary.data.overdue > 0 && <li>{`Overdue: ${summary.data.overdue}`}</li>}
          {can("complaints.manage") && !!summary.data.escalated && <li>{`Escalated: ${summary.data.escalated}`}</li>}
        </ul>
      )}
      <Link to="/complaints" className={MORE}>View complaints</Link>
    </Card>
  );
}

/** A tenant's open issues with their status, and "Report an issue". */
export function YourIssuesCard() {
  const list = useQuery({
    queryKey: [...ISSUES_KEY, "home"],
    queryFn: async () => unwrap(await api.GET("/api/v1/issues", { params: { query: { open: true, limit: 5 } } })),
  });
  return (
    <Card title="Your issues">
      {list.isPending ? (
        <p className="text-sm text-body">Loading issues</p>
      ) : list.isError ? (
        <p className="text-sm text-body">{errorText(list.error, "Couldn't load issues.")}</p>
      ) : list.data.items.length === 0 ? (
        <p className="text-sm text-body">You have no open issues.</p>
      ) : (
        <ul className="divide-y divide-surface">
          {list.data.items.map((i) => (
            <li key={i.id}>
              <IssueRow issue={i} showPriority={false} />
            </li>
          ))}
        </ul>
      )}
      <div className="mt-3 flex flex-wrap items-center gap-3">
        <Link to="/issues/new" className="inline-flex h-11 items-center rounded-xl border border-line px-4 text-sm font-semibold text-navy hover:bg-surface">
          Report an issue
        </Link>
        <Link to="/issues" className={MORE}>View all issues</Link>
      </div>
    </Card>
  );
}

/** A tenant's complaints, shown only when they have any. */
export function YourComplaintsCard() {
  const categories = complaintCategories(useSelfManaged());
  const list = useQuery({
    queryKey: [...COMPLAINTS_KEY, "home"],
    queryFn: async () => unwrap(await api.GET("/api/v1/complaints", { params: { query: { limit: 5 } } })),
  });
  if (!list.data || list.data.items.length === 0) return null;
  return (
    <Card title="Your complaints">
      <ul className="divide-y divide-surface">
        {list.data.items.map((c) => (
          <li key={c.id}>
            <ComplaintRow complaint={c} categories={categories} />
          </li>
        ))}
      </ul>
      <Link to="/complaints" className={MORE}>View all complaints</Link>
    </Card>
  );
}
