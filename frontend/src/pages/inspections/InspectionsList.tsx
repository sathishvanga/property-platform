import { useQuery } from "@tanstack/react-query";
import { Link, useSearchParams } from "react-router-dom";
import { api } from "@/api/client";
import { errorText, unwrap } from "@/api/errors";
import { useAuth } from "@/auth/AuthProvider";
import { formatDate } from "@/lib/format";
import { useCursorList } from "@/lib/useCursorList";
import { Badge, Button, Card, EmptyState, LinkRow, FilterBar, PageHeader, RecordList, SelectField, Spinner, TabButtons } from "@/ui";
import { Forbidden } from "../Forbidden";
import { options } from "../cases/labels";
import { PURPOSES, REPLIES, STATUSES, purposeText, visitText } from "./labels";
import { FollowUpList, type FollowUp } from "./FollowUps";
import { INSPECTIONS_KEY, type InspectionBucket, type InspectionItem, useRefreshInspections } from "./queries";

const LINK = "inline-flex h-11 items-center justify-center rounded-xl bg-primary px-4 text-sm font-semibold text-white hover:bg-primary-dark";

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
      <PageHeader title="Inspections" actions={action}>
        <TabButtons label="Inspection lists" tabs={tabs} current={tab.key} onChange={(key) => set("tab", key === tabs[0].key ? "" : key)} />
        {!tenant && (
          <FilterBar active={[purpose, status, property].filter(Boolean).length}>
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
          </FilterBar>
        )}
      </PageHeader>
      {tab.key === "overdue" && <DueProperties manage={manage} />}
      {tab.key === "follow_ups" ? (
        <FollowUpsTab manage={manage} property={property} />
      ) : (
        <RecordList
          list={list}
          things="inspections"
          head={["Inspection", "Home", "Visit", "Status"]}
          row={(i) => ({
            to: `/inspections/${i.id}`,
            title: `${i.reference} · ${purposeText(i.purpose, i.purpose_label)}`,
            cells: inspectionLines(i, !tenant),
            badge: <InspectionStatusBadge status={i.status} />,
          })}
          empty={
            tab.key === "all" && !purpose && !status && !property ? (
              <EmptyState title="No inspections yet" text="Inspections you can see appear here." />
            ) : (
              <EmptyState title="No inspections here" text="Look under another tab, or clear the filters, to see more." />
            )
          }
        />
      )}
    </div>
  );
}
