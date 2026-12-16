import { Navigate, useSearchParams } from "react-router-dom";
import { api } from "@/api/client";
import type { components } from "@/api/schema";
import { errorText, unwrap } from "@/api/errors";
import { useAuth } from "@/auth/AuthProvider";
import { roleGroup } from "@/layout/nav";
import { formatDate } from "@/lib/format";
import { useCursorList } from "@/lib/useCursorList";
import { Button, Card, EmptyState, LinkRow, PageHeader, SelectField, Spinner } from "@/ui";
import { Forbidden } from "../Forbidden";
import { ViewingStatus, bookedTime } from "./labels";

type ViewingListItem = components["schemas"]["ViewingListItem"];
type Status = ViewingListItem["status"];

// "outcome_needed" is a filter of its own; the rest are statuses.
const FILTER_OPTIONS = [
  { value: "", label: "All viewings" },
  { value: "requested", label: "Awaiting a time" },
  { value: "scheduled", label: "Booked" },
  { value: "outcome_needed", label: "Outcome needed" },
  { value: "attended", label: "Attended" },
  { value: "no_show", label: "No-show" },
  { value: "cancelled", label: "Cancelled" },
];

export function ViewingsList() {
  const { can, role } = useAuth();
  if (roleGroup(role) === "applicant") return <Navigate to="/my-viewings" replace />;
  if (!can("viewings.manage")) return <Forbidden />;
  return <ViewingsListBody />;
}

export function viewingLines(v: ViewingListItem): string[] {
  const when = v.starts_at && v.status !== "requested" ? bookedTime(v.starts_at, v.duration_minutes) : `Asked ${formatDate(v.created_at)}`;
  return [v.headline, `${v.address} · ${when}`];
}

function ViewingsListBody() {
  const [params, setParams] = useSearchParams();
  const filter = params.get("filter") ?? "";
  const setFilter = (value: string) => {
    const next = new URLSearchParams(params);
    if (value) next.set("filter", value);
    else next.delete("filter");
    setParams(next, { replace: true });
  };
  const list = useCursorList<ViewingListItem>(["viewings", { filter }], async (cursor) =>
    unwrap(
      await api.GET("/api/v1/viewings", {
        params: {
          query: {
            status: filter && filter !== "outcome_needed" ? (filter as Status) : undefined,
            outcome_needed: filter === "outcome_needed" ? true : undefined,
            cursor: cursor ?? undefined,
            limit: 25,
          },
        },
      }),
    ),
  );
  return (
    <div className="space-y-4">
      <PageHeader title="Viewings" subtitle="Requests awaiting a time come first, then booked viewings by time." />
      <div className="md:w-1/2">
        <SelectField label="Show" name="filter" value={filter} onChange={setFilter} options={FILTER_OPTIONS} />
      </div>
      {list.isLoading ? (
        <Spinner />
      ) : list.error && list.items.length === 0 ? (
        <EmptyState title="Couldn't load viewings" text={errorText(list.error, "Please try again.")} />
      ) : list.items.length === 0 ? (
        <EmptyState title="No viewings here" text="Viewing requests appear here when people ask to view a published listing." />
      ) : (
        <Card className="p-2 md:p-3">
          <ul className="divide-y divide-surface">
            {list.items.map((v) => (
              <li key={v.id}>
                <LinkRow
                  to={`/viewings/${v.id}`}
                  icon="clip"
                  title={v.requester_name}
                  lines={viewingLines(v)}
                  badge={<ViewingStatus status={v.status} audience="staff" confirmed={v.applicant_confirmed} outcomeNeeded={v.outcome_needed} />}
                />
              </li>
            ))}
          </ul>
          {list.hasMore && (
            <Button variant="secondary" className="mt-3 w-full" loading={list.isLoadingMore} onClick={list.loadMore}>
              Load more
            </Button>
          )}
        </Card>
      )}
    </div>
  );
}
