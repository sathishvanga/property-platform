import { useQuery } from "@tanstack/react-query";
import { Link, useSearchParams } from "react-router-dom";
import { api } from "@/api/client";
import { unwrap } from "@/api/errors";
import { useAuth } from "@/auth/AuthProvider";
import { useSelfManaged } from "@/auth/workspace";
import { formatDate } from "@/lib/format";
import { useCursorList } from "@/lib/useCursorList";
import { Badge, CheckboxField, EmptyState, FilterBar, LinkRow, PageHeader, RecordList, SelectField } from "@/ui";
import { Forbidden } from "../Forbidden";
import { COMPLAINT_STATUSES, complaintCategories, options } from "../cases/labels";
import { COMPLAINTS_KEY, type ComplaintItem } from "./queries";

const LINK = "inline-flex h-11 items-center justify-center rounded-xl bg-primary px-4 text-sm font-semibold text-white hover:bg-primary-dark";

export function ComplaintStatusBadge({ status }: { status: string }) {
  const [text, tone] = COMPLAINT_STATUSES[status] ?? [status, "gray"];
  return <Badge tone={tone}>{text}</Badge>;
}

export function ComplaintBadges({ status, overdue }: { status: string; overdue: boolean }) {
  return (
    <span className="flex flex-wrap gap-1">
      <ComplaintStatusBadge status={status} />
      {overdue && <Badge tone="red">Overdue</Badge>}
    </span>
  );
}

const complaintTitle = (c: ComplaintItem) => (c.title ? `${c.reference} · ${c.title}` : c.reference);

function complaintLines(c: ComplaintItem, categories: Record<string, string>): string[] {
  return [c.address, `${categories[c.category] ?? c.category} · Received ${formatDate(c.received_on)}`];
}

export function ComplaintRow({ complaint, categories }: { complaint: ComplaintItem; categories: Record<string, string> }) {
  return (
    <LinkRow
      to={`/complaints/${complaint.id}`}
      icon="flag"
      title={complaintTitle(complaint)}
      lines={complaintLines(complaint, categories)}
      badge={<ComplaintBadges status={complaint.status} overdue={complaint.overdue} />}
    />
  );
}

/** Complaints the person can see (spec 8a, section 11): tenants their own, the managing side all
 * with filters, landlords summaries of complaints about their properties. */
export function ComplaintsList() {
  const { can } = useAuth();
  if (!can("complaints.view")) return <Forbidden />;
  return <ComplaintsListBody />;
}

function ComplaintsListBody() {
  const { can } = useAuth();
  const selfManaged = useSelfManaged();
  const categories = complaintCategories(selfManaged);
  const [params, setParams] = useSearchParams();
  const managing = can("complaints.manage");
  const tenant = can("complaints.raise");
  const status = params.get("status") ?? "";
  const category = params.get("category") ?? "";
  const property = params.get("property") ?? "";
  const overdue = params.get("overdue") === "true";
  const mine = params.get("handler") === "me";
  const set = (key: string, value: string) => {
    const next = new URLSearchParams(params);
    if (value) next.set(key, value);
    else next.delete(key);
    setParams(next, { replace: true });
  };
  const properties = useQuery({
    queryKey: ["properties", "complaint-filter"],
    enabled: managing,
    queryFn: async () => {
      const page = unwrap(await api.GET("/api/v1/properties", { params: { query: { limit: 100 } } }));
      return page.items.map((p) => ({ value: p.id, label: `${p.address_line1}, ${p.town} ${p.postcode}` }));
    },
  });
  const filters = { status, category, property, overdue, mine };
  const list = useCursorList<ComplaintItem>([...COMPLAINTS_KEY, filters], async (cursor) =>
    unwrap(
      await api.GET("/api/v1/complaints", {
        params: {
          query: {
            status: (status || undefined) as ComplaintItem["status"] | undefined,
            category: (category || undefined) as ComplaintItem["category"] | undefined,
            property_id: property || undefined,
            overdue: overdue || undefined,
            handler: mine ? "me" : undefined,
            cursor: cursor ?? undefined,
            limit: 25,
          },
        },
      }),
    ),
  );
  const action = tenant ? (
    <Link to="/complaints/new" className={LINK}>Make a complaint</Link>
  ) : managing ? (
    <Link to="/complaints/new" className={LINK}>Record a complaint</Link>
  ) : null;
  return (
    <div className="space-y-4">
      <PageHeader title="Complaints" actions={action}>
        {managing && (
          <FilterBar active={[status, category, property, overdue, mine].filter(Boolean).length}>
            <SelectField label="Status" name="status" value={status} onChange={(v) => set("status", v)} options={[{ value: "", label: "Any status" }, ...options(Object.fromEntries(Object.entries(COMPLAINT_STATUSES).map(([k, [t]]) => [k, t])))]} />
            <SelectField label="Category" name="category" value={category} onChange={(v) => set("category", v)} options={[{ value: "", label: "Any category" }, ...options(categories)]} />
            <SelectField label="Property" name="property" value={property} onChange={(v) => set("property", v)} options={[{ value: "", label: "All properties" }, ...(properties.data ?? [])]} />
            <CheckboxField label="Overdue only" name="overdue" checked={overdue} onChange={(v) => set("overdue", v ? "true" : "")} />
            <CheckboxField label="Assigned to me" name="mine" checked={mine} onChange={(v) => set("handler", v ? "me" : "")} />
          </FilterBar>
        )}
      </PageHeader>
      <RecordList
        list={list}
        things="complaints"
        head={["Complaint", "Home", "Details", "Status"]}
        row={(c) => ({ to: `/complaints/${c.id}`, title: complaintTitle(c), cells: complaintLines(c, categories), badge: <ComplaintBadges status={c.status} overdue={c.overdue} /> })}
        empty={<EmptyState title="No complaints" text="Formal complaints about how a tenancy is managed appear here." />}
      />
    </div>
  );
}
