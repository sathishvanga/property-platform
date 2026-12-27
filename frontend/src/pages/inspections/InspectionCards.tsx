import { useMutation, useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { Link } from "react-router-dom";
import { api } from "@/api/client";
import { errorText, fieldErrors, unwrap } from "@/api/errors";
import { useAuth } from "@/auth/AuthProvider";
import { formatDate, todayIso } from "@/lib/format";
import { Button, Card, DateField, Dialog, FormError, SelectField } from "@/ui";
import { InspectionRow } from "./InspectionsList";
import { REPLIES, visitText } from "./labels";
import { INSPECTIONS_KEY, type InspectionItem } from "./queries";
import type { components } from "@/api/schema";

const MORE = "inline-flex h-11 items-center text-sm font-semibold text-primary";
const ACTION = "inline-flex h-11 items-center rounded-xl border border-line px-4 text-sm font-semibold text-navy hover:bg-surface";
const INTERVALS = [1, 2, 3, 4, 6, 12];

type Filter = {
  property_id?: string;
  tenancy_id?: string;
  status?: components["schemas"]["InspectionListItem"]["status"];
  purpose?: components["schemas"]["InspectionListItem"]["purpose"];
};

/** The API sorts by latest activity, not by date, so the cards ask for its largest page and choose. */
function useInspections(filter: Filter, key: string, enabled = true) {
  return useQuery({
    queryKey: [...INSPECTIONS_KEY, key, filter],
    enabled,
    queryFn: async () => unwrap(await api.GET("/api/v1/inspections", { params: { query: { ...filter, limit: 100 } } })).items,
  });
}

const visitKey = (i: InspectionItem) => `${i.planned_on ?? ""} ${i.time_from ?? ""}`;

/** The soonest scheduled visit dated today or later. */
function nextVisit(items: InspectionItem[]): InspectionItem | undefined {
  const today = todayIso();
  return items
    .filter((i) => i.status === "scheduled" && i.planned_on !== null && i.planned_on >= today)
    .sort((a, b) => visitKey(a).localeCompare(visitKey(b)))[0];
}

/** The completed inspections, most recent visit first. */
function completed(items: InspectionItem[]): InspectionItem[] {
  return items.filter((i) => i.status === "completed").sort((a, b) => visitKey(b).localeCompare(visitKey(a)));
}

function ListError({ error }: { error: unknown }) {
  return <p className="text-sm text-body">{errorText(error, "Couldn't load inspections.")}</p>;
}

function CountLink({ label, count, tab }: { label: string; count: number | null | undefined; tab: string }) {
  if (!count) return null;
  return (
    <li>
      <Link className="inline-flex min-h-11 items-center text-sm text-navy hover:text-primary" to={tab ? `/inspections?tab=${tab}` : "/inspections"}>
        {`${label}: ${count}`}
      </Link>
    </li>
  );
}

/** Home "Inspections" (spec 8b, section 11): counts for the managing side and landlords, the next
 * proposed visit and reports to read for tenants. */
export function HomeInspectionsCard() {
  const { can } = useAuth();
  const manage = can("inspections.manage");
  const landlord = can("inspections.request");
  const summary = useQuery({
    queryKey: [...INSPECTIONS_KEY, "summary"],
    queryFn: async () => unwrap(await api.GET("/api/v1/inspections/summary")),
  });
  const scheduled = useInspections({ status: "scheduled" }, "next", !manage && !landlord);
  const next = nextVisit(scheduled.data ?? []);
  const s = summary.data;
  const counts = [s?.upcoming, s?.overdue, s?.awaiting_report, s?.requests, s?.awaiting_acknowledgement];
  if (s && counts.every((n) => !n) && (manage || landlord || (scheduled.isSuccess && !next))) return null;
  return (
    <Card title="Inspections">
      {summary.isPending ? (
        <p className="text-sm text-body">Loading inspections</p>
      ) : summary.isError ? (
        <ListError error={summary.error} />
      ) : manage || landlord ? (
        <ul aria-label="Inspection counts">
          <CountLink label="Upcoming" count={s?.upcoming} tab="" />
          <CountLink label="Overdue" count={s?.overdue} tab="overdue" />
          {manage && <CountLink label="Awaiting report" count={s?.awaiting_report} tab="awaiting_report" />}
          <CountLink label="Requests" count={s?.requests} tab="requests" />
          {landlord && <CountLink label="Reports to acknowledge" count={s?.awaiting_acknowledgement} tab="to_acknowledge" />}
        </ul>
      ) : (
        <div className="space-y-2 text-sm">
          {scheduled.isPending ? (
            <p className="text-body">Loading inspections</p>
          ) : scheduled.isError ? (
            <ListError error={scheduled.error} />
          ) : next ? (
            <Link className="block font-semibold text-navy hover:text-primary" to={`/inspections/${next.id}`}>
              {`Next proposed visit: ${visitText(next)}`}
              {next.tenant_response === "none" && <span className="ml-2 text-warning">Reply needed</span>}
            </Link>
          ) : (
            <p className="text-body">No visit proposed</p>
          )}
          {!!s?.awaiting_acknowledgement && <p className="text-navy">{`Reports to read: ${s.awaiting_acknowledgement}`}</p>}
        </div>
      )}
      <Link to="/inspections" className={MORE}>View inspections</Link>
    </Card>
  );
}

function PlanDialog({ propertyId, interval, startsOn, onClose }: { propertyId: string; interval: number | null; startsOn: string | null; onClose: () => void }) {
  const [months, setMonths] = useState(interval ? String(interval) : "");
  const [start, setStart] = useState(startsOn ?? "");
  const [problem, setProblem] = useState<Record<string, string | undefined>>({});
  const save = useMutation({
    mutationFn: async () =>
      unwrap(
        await api.PUT("/api/v1/properties/{property_id}/inspection-plan", {
          params: { path: { property_id: propertyId } },
          body: { interval_months: months ? Number(months) : null, starts_on: months ? start : null },
        }),
      ),
    onSuccess: onClose,
  });
  const server = fieldErrors(save.error);
  return (
    <Dialog open panel title="Regular inspections" onClose={onClose}>
      <form
        noValidate
        className="space-y-3"
        onSubmit={(e) => {
          e.preventDefault();
          const found = { starts_on: months && !start ? "Choose when the first inspection is due" : undefined };
          setProblem(found);
          if (!found.starts_on) save.mutate();
        }}
      >
        <SelectField
          label="How often?"
          name="interval_months"
          value={months}
          onChange={setMonths}
          options={[{ value: "", label: "No regular inspections" }, ...INTERVALS.map((m) => ({ value: String(m), label: m === 1 ? "Every month" : `Every ${m} months` }))]}
          error={server.interval_months}
        />
        {months && <DateField label="First due on" name="starts_on" value={start} onChange={setStart} error={problem.starts_on ?? server.starts_on} required />}
        <FormError error={Object.keys(server).length ? null : save.error} fallback="Could not save the plan" />
        <div className="flex justify-end gap-2">
          <Button type="button" variant="secondary" onClick={onClose}>
            Cancel
          </Button>
          <Button type="submit" loading={save.isPending}>
            Save
          </Button>
        </div>
      </form>
    </Dialog>
  );
}

/** The property's "Inspections" card: the plan, the next visit, the latest report and the action. */
export function PropertyInspectionsCard({ propertyId, archived }: { propertyId: string; archived: boolean }) {
  const { can } = useAuth();
  const manage = can("inspections.manage");
  const [editing, setEditing] = useState(false);
  const plan = useQuery({
    queryKey: [...INSPECTIONS_KEY, "plan", propertyId],
    queryFn: async () => unwrap(await api.GET("/api/v1/properties/{property_id}/inspection-plan", { params: { path: { property_id: propertyId } } })),
  });
  const list = useInspections({ property_id: propertyId }, "property-card");
  const items = list.data ?? [];
  const upcoming = nextVisit(items);
  const latest = completed(items).find((i) => i.latest_version !== null);
  const p = plan.data;
  const planText = p?.interval_months
    ? `Every ${p.interval_months === 1 ? "month" : `${p.interval_months} months`}${p.next_due_on ? `, next due ${formatDate(p.next_due_on)}` : ""}`
    : "No regular inspections";
  return (
    <Card title="Inspections">
      <div className="space-y-2 text-sm">
        <p className="flex flex-wrap items-center gap-2 text-navy">
          {plan.isPending ? "Loading plan" : plan.isError ? errorText(plan.error, "Couldn't load the inspection plan.") : planText}
          {manage && !archived && !plan.isError && (
            <button type="button" className="min-h-11 font-semibold text-primary" aria-label="Change inspection plan" onClick={() => setEditing(true)}>
              Change
            </button>
          )}
        </p>
        {list.isError && <ListError error={list.error} />}
        {upcoming && <p className="text-body">{`Next visit: ${visitText(upcoming)}`}</p>}
        {latest && (
          <Link className="font-semibold text-primary" to={`/inspections/${latest.id}/reports/${latest.latest_version}`}>
            {`Latest report: ${latest.reference}, version ${latest.latest_version}`}
          </Link>
        )}
      </div>
      <div className="mt-3 flex flex-wrap items-center gap-3">
        {!archived && (manage || can("inspections.request")) && (
          <Link to={`/inspections/new?property=${propertyId}`} className={ACTION}>
            {manage ? "Schedule an inspection" : "Request an inspection"}
          </Link>
        )}
        <Link to={`/inspections?property=${propertyId}&tab=all`} className={MORE}>View all inspections</Link>
      </div>
      {editing && p && <PlanDialog propertyId={propertyId} interval={p.interval_months} startsOn={p.starts_on} onClose={() => {
        setEditing(false);
        void plan.refetch();
      }} />}
    </Card>
  );
}

function moveLine(items: InspectionItem[], purpose: "check_in" | "check_out", label: string): string {
  const done = completed(items).find((i) => i.purpose === purpose);
  return done ? `${label}: completed ${done.planned_on ? formatDate(done.planned_on) : ""}`.trim() : `${label}: not recorded`;
}

/** The tenancy's "Inspections" card: check-in and check-out, then the other inspections. */
export function TenancyInspectionsCard({ tenancyId, propertyId, active }: { tenancyId: string; propertyId: string; active: boolean }) {
  const { can } = useAuth();
  const list = useInspections({ tenancy_id: tenancyId }, "tenancy-card");
  const checkIn = useInspections({ tenancy_id: tenancyId, purpose: "check_in", status: "completed" }, "check-in");
  const checkOut = useInspections({ tenancy_id: tenancyId, purpose: "check_out", status: "completed" }, "check-out");
  const items = list.data ?? [];
  const error = list.error ?? checkIn.error ?? checkOut.error;
  return (
    <Card title="Inspections">
      {error ? (
        <ListError error={error} />
      ) : list.isPending || checkIn.isPending || checkOut.isPending ? (
        <p className="text-sm text-body">Loading inspections</p>
      ) : (
        <>
          <ul aria-label="Check-in and check-out" className="text-sm text-navy">
            <li>{moveLine(checkIn.data ?? [], "check_in", "Check-in")}</li>
            <li>{moveLine(checkOut.data ?? [], "check_out", "Check-out")}</li>
          </ul>
          {items.length > 0 && (
            <ul className="mt-2 divide-y divide-surface">
              {items.map((i) => (
                <li key={i.id}>
                  <InspectionRow inspection={i} showReply />
                </li>
              ))}
            </ul>
          )}
        </>
      )}
      {active && can("inspections.manage") && (
        <Link to={`/inspections/new?property=${propertyId}&tenancy=${tenancyId}`} className={`${ACTION} mt-3`}>
          Schedule an inspection
        </Link>
      )}
    </Card>
  );
}

/** My tenancy "Inspections": the next proposed visit with the reply status, and shared reports. */
export function MyTenancyInspectionsCard({ tenancyId }: { tenancyId: string }) {
  const list = useInspections({ tenancy_id: tenancyId }, "my-tenancy-card");
  const items = list.data ?? [];
  const next = nextVisit(items);
  const reports = items.filter((i) => i.latest_version !== null);
  return (
    <Card title="Inspections">
      {list.isPending ? (
        <p className="text-sm text-body">Loading inspections</p>
      ) : list.isError ? (
        <ListError error={list.error} />
      ) : (
        <div className="space-y-2 text-sm">
          {next ? (
            <Link className="block font-semibold text-navy hover:text-primary" to={`/inspections/${next.id}`}>
              {`Proposed visit: ${visitText(next)} · ${next.tenant_response === "none" || !next.tenant_response ? "Reply needed" : `You replied: ${REPLIES[next.tenant_response]}`}`}
            </Link>
          ) : (
            <p className="text-body">No visit proposed</p>
          )}
          {reports.length === 0 ? (
            <p className="text-body">No reports shared with you yet</p>
          ) : (
            <ul aria-label="Shared reports">
              {reports.map((i) => (
                <li key={i.id}>
                  <Link className="inline-flex min-h-11 items-center font-semibold text-primary" to={`/inspections/${i.id}/reports/${i.latest_version}`}>
                    {`${i.reference} report, version ${i.latest_version}`}
                  </Link>
                </li>
              ))}
            </ul>
          )}
        </div>
      )}
      <Link to="/inspections" className={MORE}>View inspections</Link>
    </Card>
  );
}
