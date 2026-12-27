import { useQuery } from "@tanstack/react-query";
import { Link, useSearchParams } from "react-router-dom";
import { api } from "@/api/client";
import { unwrap } from "@/api/errors";
import { useAuth } from "@/auth/AuthProvider";
import { formatDate } from "@/lib/format";
import { useCursorList } from "@/lib/useCursorList";
import { Badge, CheckboxField, EmptyState, FilterBar, LinkRow, PageHeader, RecordList, SelectField } from "@/ui";
import { Forbidden } from "../Forbidden";
import { ISSUE_CATEGORIES, ISSUE_STATUSES, PRIORITIES, options } from "../cases/labels";
import { ISSUES_KEY, type IssueItem } from "./queries";

const LINK = "inline-flex h-11 items-center justify-center rounded-xl bg-primary px-4 text-sm font-semibold text-white hover:bg-primary-dark";

export function IssueStatusBadge({ status }: { status: string }) {
  const [text, tone] = ISSUE_STATUSES[status] ?? [status, "gray"];
  return <Badge tone={tone}>{text}</Badge>;
}

/** Address, category, priority (when shown) and last update of a row. */
export function issueLines(i: IssueItem, showPriority: boolean): string[] {
  const second = [ISSUE_CATEGORIES[i.category] ?? i.category, showPriority ? `${PRIORITIES[i.priority]} priority` : null, `Updated ${formatDate(i.last_activity_at)}`];
  return [i.address, second.filter(Boolean).join(" · ")];
}

export function IssueRow({ issue, showPriority }: { issue: IssueItem; showPriority: boolean }) {
  return (
    <LinkRow
      to={`/issues/${issue.id}`}
      icon="alert"
      title={`${issue.reference} · ${issue.title}`}
      lines={issueLines(issue, showPriority)}
      badge={<IssueStatusBadge status={issue.status} />}
    />
  );
}

function usePropertyOptions(enabled: boolean) {
  return useQuery({
    queryKey: ["properties", "issue-filter"],
    enabled,
    queryFn: async () => {
      const page = unwrap(await api.GET("/api/v1/properties", { params: { query: { limit: 100 } } }));
      return page.items.map((p) => ({ value: p.id, label: `${p.address_line1}, ${p.town} ${p.postcode}` }));
    },
  });
}

/** Issues the person can see (spec 8a, section 11): open only by default, with filters. */
export function IssuesList() {
  const { can } = useAuth();
  if (!can("issues.view")) return <Forbidden />;
  return <IssuesListBody />;
}

function IssuesListBody() {
  const { can } = useAuth();
  const [params, setParams] = useSearchParams();
  const managing = can("issues.manage");
  const tenant = can("issues.report");
  const showPriority = !tenant;
  // A tenant sees every issue they reported: one marked fixed must not vanish, it can be reopened.
  const open = tenant ? params.get("open") === "true" : params.get("open") !== "false";
  const status = params.get("status") ?? "";
  const priority = params.get("priority") ?? "";
  const category = params.get("category") ?? "";
  const property = params.get("property") ?? "";
  const mine = params.get("handler") === "me";
  const set = (key: string, value: string) => {
    const next = new URLSearchParams(params);
    if (value) next.set(key, value);
    else next.delete(key);
    setParams(next, { replace: true });
  };
  const properties = usePropertyOptions(!tenant);
  const filters = { open, status, priority, category, property, mine };
  const list = useCursorList<IssueItem>([...ISSUES_KEY, filters], async (cursor) =>
    unwrap(
      await api.GET("/api/v1/issues", {
        params: {
          query: {
            open,
            status: (status || undefined) as IssueItem["status"] | undefined,
            priority: (priority || undefined) as IssueItem["priority"] | undefined,
            category: (category || undefined) as IssueItem["category"] | undefined,
            property_id: property || undefined,
            handler: mine ? "me" : undefined,
            cursor: cursor ?? undefined,
            limit: 25,
          },
        },
      }),
    ),
  );
  const action = tenant ? (
    <Link to="/issues/new" className={LINK}>Report an issue</Link>
  ) : managing ? (
    <Link to="/issues/new" className={LINK}>Record an issue</Link>
  ) : null;
  return (
    <div className="space-y-4">
      <PageHeader title="Issues" actions={action}>
        <FilterBar active={[status, priority, category, property, mine].filter(Boolean).length}>
          <SelectField label="Status" name="status" value={status} onChange={(v) => set("status", v)} options={[{ value: "", label: "Any status" }, ...options(Object.fromEntries(Object.entries(ISSUE_STATUSES).map(([k, [t]]) => [k, t])))]} />
          {showPriority && (
            <SelectField label="Priority" name="priority" value={priority} onChange={(v) => set("priority", v)} options={[{ value: "", label: "Any priority" }, ...options(PRIORITIES)]} />
          )}
          <SelectField label="Category" name="category" value={category} onChange={(v) => set("category", v)} options={[{ value: "", label: "Any category" }, ...options(ISSUE_CATEGORIES)]} />
          {!tenant && (
            <SelectField label="Property" name="property" value={property} onChange={(v) => set("property", v)} options={[{ value: "", label: "All properties" }, ...(properties.data ?? [])]} />
          )}
          <CheckboxField label="Open only" name="open" checked={open} onChange={(v) => set("open", v === !tenant ? "" : String(v))} />
          {managing && <CheckboxField label="Assigned to me" name="mine" checked={mine} onChange={(v) => set("handler", v ? "me" : "")} />}
        </FilterBar>
      </PageHeader>
      <RecordList
        list={list}
        things="issues"
        head={["Issue", "Home", "Details", "Status"]}
        row={(i) => ({
          to: `/issues/${i.id}`,
          title: `${i.reference} · ${i.title}`,
          cells: issueLines(i, showPriority),
          badge: <IssueStatusBadge status={i.status} />,
        })}
        empty={
          status || priority || category || property || mine ? (
            <EmptyState title="No issues match your filters" text="Change or clear the filters to see more." />
          ) : open ? (
            <EmptyState title="No open issues" text="Issues that are fixed or closed are hidden. Untick Open only to see them." />
          ) : (
            <EmptyState title="No issues reported" text="Issues reported about a tenancy or a property appear here." />
          )
        }
      />
    </div>
  );
}
