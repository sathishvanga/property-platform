import { useQuery } from "@tanstack/react-query";
import { Link, useSearchParams } from "react-router-dom";
import { api } from "@/api/client";
import { errorText, unwrap } from "@/api/errors";
import { useAuth } from "@/auth/AuthProvider";
import { formatDate } from "@/lib/format";
import { useCursorList } from "@/lib/useCursorList";
import { Badge, Button, Card, EmptyState, LinkRow, PageHeader, SelectField, Spinner } from "@/ui";
import { Forbidden } from "../Forbidden";
import { options } from "../cases/labels";
import { PURPOSES, REPLIES, STATUSES, purposeText, visitText } from "./labels";
import { FollowUpList, type FollowUp } from "./FollowUps";
import { INSPECTIONS_KEY, type InspectionBucket, type InspectionItem, useRefreshInspections } from "./queries";

const LINK = "inline-flex h-11 w-full items-center justify-center rounded-xl bg-primary px-4 text-sm font-semibold text-white hover:bg-primary-dark md:w-auto";

type Tab = { key: string; label: string; bucket?: InspectionBucket; status?: InspectionItem["status"] };

const MANAGE_TABS: Tab[] = [
  { key: "upcoming", label: "Upcoming", bucket: "upcoming" },
  { key: "overdue", label: "Overdue", bucket: "overdue" },
  { key: "awaiting_report", label: "Awaiting report", bucket: "awaiting_report" },
  { key: "requests", label: "Requests", bucket: "requests" },
  { key: "all", label: "All" },
  { key: "follow_ups", label: "Follow-ups" },
];
const LANDLORD_TABS: Tab[] = [
  { key: "upcoming", label: "Upcoming", bucket: "upcoming" },
  { key: "overdue", label: "Overdue", bucket: "overdue" },
  { key: "to_acknowledge", label: "To acknowledge", bucket: "awaiting_acknowledgement" },
  { key: "requests", label: "Requests", bucket: "requests" },
  { key: "all", label: "All" },
  { key: "follow_ups", label: "Follow-ups" },
];
const TENANT_TABS: Tab[] = [
  { key: "upcoming", label: "Upcoming", bucket: "upcoming" },
  { key: "reports", label: "Reports", status: "completed" },
];

export function InspectionStatusBadge({ status }: { status: string }) {
  const [text, tone] = STATUSES[status] ?? [status, "gray"];
  return <Badge tone={tone}>{text}</Badge>;
}

/** Address, then the visit, the latest report version and (not for tenants) the reply. */
export function inspectionLines(i: InspectionItem, showReply: boolean): string[] {
  const second = [
    visitText(i),
    i.latest_version ? `Report v${i.latest_version}` : null,
    showReply && i.tenant_response && i.status === "scheduled" ? `Tenant: ${REPLIES[i.tenant_response]}` : null,
  ];
  return [i.address, second.filter(Boolean).join(" · ")];
}

export function InspectionRow({ inspection, showReply }: { inspection: InspectionItem; showReply: boolean }) {
  return (
    <LinkRow
      to={`/inspections/${inspection.id}`}
      icon="clip"
      title={`${inspection.reference} · ${purposeText(inspection.purpose, inspection.purpose_label)}`}
      lines={inspectionLines(inspection, showReply)}
      badge={<InspectionStatusBadge status={inspection.status} />}
    />
  );
}

function usePropertyOptions(enabled: boolean) {
  return useQuery({
    queryKey: ["properties", "inspection-filter"],
    enabled,
    queryFn: async () => {
      const page = unwrap(await api.GET("/api/v1/properties", { params: { query: { limit: 100 } } }));
      return page.items.map((p) => ({ value: p.id, label: `${p.address_line1}, ${p.town} ${p.postcode}` }));
    },
  });
}

/** Properties a plan made due before today with nothing arranged (the Overdue tab). */
function DueProperties({ manage }: { manage: boolean }) {
  const due = useQuery({
    queryKey: [...INSPECTIONS_KEY, "due-properties"],
    queryFn: async () => unwrap(await api.GET("/api/v1/inspections/due-properties", { params: { query: { limit: 100 } } })),
  });
  const items = due.data?.items ?? [];
  if (items.length === 0) return null;
  return (
    <Card title="Properties due an inspection">
      <ul className="divide-y divide-surface">
        {items.map((d) => (
          <li key={d.property_id} className="flex flex-wrap items-center justify-between gap-2 py-3 text-sm">
            <span className="text-navy">{`${d.address}: inspection due since ${formatDate(d.next_due_on)}`}</span>
            <Link className="inline-flex min-h-11 items-center font-semibold text-primary" to={`/inspections/new?property=${d.property_id}`}>
              {manage ? "Schedule" : "Request"}
            </Link>
          </li>
        ))}
      </ul>
    </Card>
  );
}

/** Open follow-ups across inspections (the "Follow-ups" filter, spec 8b, section 11). */
function FollowUpsTab({ manage, property }: { manage: boolean; property: string }) {
  const refresh = useRefreshInspections();
  const list = useCursorList<FollowUp>([...INSPECTIONS_KEY, "follow-ups", property], async (cursor) =>
    unwrap(
      await api.GET("/api/v1/inspection-follow-ups", {
        params: { query: { status: "open", property_id: property || undefined, cursor: cursor ?? undefined, limit: 25 } },
      }),
    ),
  );
  if (list.isLoading) return <Spinner />;
  if (list.error && list.items.length === 0) return <EmptyState title="Couldn't load follow-ups" text={errorText(list.error, "Please try again.")} />;
  if (list.items.length === 0) return <EmptyState title="No open follow-ups" text="Observations flagged for follow-up in a published report appear here." />;
  return (
    <Card className="p-2 md:p-3">
      <FollowUpList items={list.items} manage={manage} showInspection onDone={async () => refresh()} />
      {list.hasMore && (
        <Button variant="secondary" className="mt-3 w-full" loading={list.isLoadingMore} onClick={list.loadMore}>
          Load more
        </Button>
      )}
    </Card>
  );
}

/** Inspections the person can see (spec 8b, section 11): tabs by role, filters, overdue properties. */
export function InspectionsList() {
  const { can } = useAuth();
  if (!can("inspections.view")) return <Forbidden />;
  return <InspectionsListBody />;
}

function InspectionsListBody() {
  const { can } = useAuth();
  const [params, setParams] = useSearchParams();
  const manage = can("inspections.manage");
  const landlord = can("inspections.request");
  const tenant = !manage && !landlord;
  const tabs = manage ? MANAGE_TABS : landlord ? LANDLORD_TABS : TENANT_TABS;
  const tab = tabs.find((t) => t.key === params.get("tab")) ?? tabs[0];
  const purpose = params.get("purpose") ?? "";
  // The status filter belongs to the All tab; the other tabs keep their own fixed status.
  const status = tab.key === "all" ? (params.get("status") ?? "") : "";
  const property = params.get("property") ?? "";
  const set = (key: string, value: string) => {
    const next = new URLSearchParams(params);
    if (value) next.set(key, value);
    else next.delete(key);
    setParams(next, { replace: true });
  };
  const properties = usePropertyOptions(!tenant);
  const filters = { tab: tab.key, purpose, status, property };
  const list = useCursorList<InspectionItem>([...INSPECTIONS_KEY, filters], async (cursor) =>
    unwrap(
      await api.GET("/api/v1/inspections", {
        params: {
          query: {
            bucket: tab.bucket,
            status: (tab.status ?? (status || undefined)) as InspectionItem["status"] | undefined,
            purpose: (purpose || undefined) as InspectionItem["purpose"] | undefined,
            property_id: property || undefined,
            cursor: cursor ?? undefined,
            limit: 25,
          },
        },
      }),
    ),
  );
  const action = manage ? (
    <Link to="/inspections/new" className={LINK}>Schedule an inspection</Link>
  ) : landlord ? (
    <Link to="/inspections/new" className={LINK}>Request an inspection</Link>
  ) : null;
  return (
    <div className="space-y-4">
      <PageHeader title="Inspections" actions={action} />
      <nav aria-label="Inspection lists" className="flex flex-wrap gap-2">
        {tabs.map((t) => (
          <button
            key={t.key}
            type="button"
            aria-pressed={t.key === tab.key}
            onClick={() => set("tab", t.key === tabs[0].key ? "" : t.key)}
            className={`min-h-11 rounded-xl px-4 text-sm font-semibold ${t.key === tab.key ? "bg-primary text-white" : "bg-white text-navy ring-1 ring-line"}`}
          >
            {t.label}
          </button>
        ))}
      </nav>
      {!tenant && (
        <Card>
          <div className="grid gap-3 md:grid-cols-3">
            <SelectField label="Purpose" name="purpose" value={purpose} onChange={(v) => set("purpose", v)} options={[{ value: "", label: "Any purpose" }, ...options(PURPOSES)]} />
            {tab.key === "all" && (
              <SelectField
                label="Status"
                name="status"
                value={status}
                onChange={(v) => set("status", v)}
                options={[{ value: "", label: "Any status" }, ...options(Object.fromEntries(Object.entries(STATUSES).map(([k, [t]]) => [k, t])))]}
              />
            )}
            <SelectField label="Property" name="property" value={property} onChange={(v) => set("property", v)} options={[{ value: "", label: "All properties" }, ...(properties.data ?? [])]} />
          </div>
        </Card>
      )}
      {tab.key === "overdue" && <DueProperties manage={manage} />}
      {tab.key === "follow_ups" ? (
        <FollowUpsTab manage={manage} property={property} />
      ) : list.isLoading ? (
        <Spinner />
      ) : list.error && list.items.length === 0 ? (
        <EmptyState title="Couldn't load inspections" text={errorText(list.error, "Please try again.")} />
      ) : list.items.length === 0 ? (
        <EmptyState title="No inspections yet" text="Inspections you can see appear here." />
      ) : (
        <Card className="p-2 md:p-3">
          <ul className="divide-y divide-surface">
            {list.items.map((i) => (
              <li key={i.id}>
                <InspectionRow inspection={i} showReply={!tenant} />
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
