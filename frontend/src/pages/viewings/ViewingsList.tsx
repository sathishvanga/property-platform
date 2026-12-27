import { Navigate, useSearchParams } from "react-router-dom";
import { api } from "@/api/client";
import type { components } from "@/api/schema";
import { unwrap } from "@/api/errors";
import { useAuth } from "@/auth/AuthProvider";
import { roleGroup } from "@/layout/nav";
import { formatDate } from "@/lib/format";
import { useCursorList } from "@/lib/useCursorList";
import { EmptyState, FilterBar, PageHeader, RecordList, SelectField } from "@/ui";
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
      <PageHeader title="Viewings" subtitle="Requests awaiting a time come first, then booked viewings by time.">
        <FilterBar active={filter ? 1 : 0}>
          <SelectField label="Show" name="filter" value={filter} onChange={setFilter} options={FILTER_OPTIONS} />
        </FilterBar>
      </PageHeader>
      <RecordList
        list={list}
        things="viewings"
        head={["Name", "Listing", "Home and time", "Status"]}
        row={(v) => ({
          to: `/viewings/${v.id}`,
          title: v.requester_name,
          cells: viewingLines(v),
          badge: <ViewingStatus status={v.status} audience="staff" confirmed={v.applicant_confirmed} outcomeNeeded={v.outcome_needed} />,
        })}
        empty={<EmptyState title="No viewings here" text="Viewing requests appear here when people ask to view a published listing." />}
      />
    </div>
  );
}
