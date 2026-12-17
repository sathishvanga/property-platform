import { useQuery } from "@tanstack/react-query";
import { Link, useSearchParams } from "react-router-dom";
import { api } from "@/api/client";
import { errorText, unwrap } from "@/api/errors";
import { useAuth } from "@/auth/AuthProvider";
import { useSelfManaged } from "@/auth/workspace";
import { formatDate } from "@/lib/format";
import { useCursorList } from "@/lib/useCursorList";
import { Badge, Button, Card, CheckboxField, EmptyState, LinkRow, PageHeader, SelectField, Spinner } from "@/ui";
import { Forbidden } from "../Forbidden";
import { COMPLAINT_STATUSES, complaintCategories, options } from "../cases/labels";
import { COMPLAINTS_KEY, type ComplaintItem } from "./queries";

const LINK = "inline-flex h-11 w-full items-center justify-center rounded-xl bg-primary px-4 text-sm font-semibold text-white hover:bg-primary-dark md:w-auto";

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

export function ComplaintRow({ complaint, categories }: { complaint: ComplaintItem; categories: Record<string, string> }) {
  const lines = [complaint.address, `${categories[complaint.category] ?? complaint.category} · Received ${formatDate(complaint.received_on)}`];
  return (
    <LinkRow
      to={`/complaints/${complaint.id}`}
      icon="flag"
      title={complaint.title ? `${complaint.reference} · ${complaint.title}` : complaint.reference}
      lines={lines}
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
      <PageHeader title="Complaints" actions={action} />
      {managing && (
        <Card>
          <div className="grid gap-3 md:grid-cols-3">
            <SelectField label="Status" name="status" value={status} onChange={(v) => set("status", v)} options={[{ value: "", label: "Any status" }, ...options(Object.fromEntries(Object.entries(COMPLAINT_STATUSES).map(([k, [t]]) => [k, t])))]} />
            <SelectField label="Category" name="category" value={category} onChange={(v) => set("category", v)} options={[{ value: "", label: "Any category" }, ...options(categories)]} />
            <SelectField label="Property" name="property" value={property} onChange={(v) => set("property", v)} options={[{ value: "", label: "All properties" }, ...(properties.data ?? [])]} />
          </div>
          <div className="mt-2 flex flex-wrap gap-x-6">
            <CheckboxField label="Overdue only" name="overdue" checked={overdue} onChange={(v) => set("overdue", v ? "true" : "")} />
            <CheckboxField label="Assigned to me" name="mine" checked={mine} onChange={(v) => set("handler", v ? "me" : "")} />
          </div>
        </Card>
      )}
      {list.isLoading ? (
        <Spinner />
      ) : list.error && list.items.length === 0 ? (
        <EmptyState title="Couldn't load complaints" text={errorText(list.error, "Please try again.")} />
      ) : list.items.length === 0 ? (
        <EmptyState title="No complaints" text="Formal complaints about how a tenancy is managed appear here." />
      ) : (
        <Card className="p-2 md:p-3">
          <ul className="divide-y divide-surface">
            {list.items.map((c) => (
              <li key={c.id}>
                <ComplaintRow complaint={c} categories={categories} />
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
