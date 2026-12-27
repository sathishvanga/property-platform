import { useQuery } from "@tanstack/react-query";
import { useId, useState } from "react";
import { Navigate, useParams } from "react-router-dom";
import { api } from "@/api/client";
import type { components } from "@/api/schema";
import { unwrap } from "@/api/errors";
import { useAuth } from "@/auth/AuthProvider";
import { roleGroup } from "@/layout/nav";
import { formatDate, formatDateTime, formatMoney } from "@/lib/format";
import { EMPLOYMENT_STATUS_LABELS, PERSON_KIND_LABELS, label } from "@/lib/labels";
import { Badge, Button, Card, KeyValue, LoadError, PageHeader, Spinner, StatusBadge, Steps } from "@/ui";
import { Forbidden } from "../Forbidden";
import { CheckDialog } from "./CheckDialog";
import { DecisionPanel } from "./DecisionPanel";
import { staffSteps } from "./steps";

type ApplicationOut = components["schemas"]["ApplicationOut"];
type Person = components["schemas"]["ApplicationPersonOut"];
type CheckOut = components["schemas"]["CheckOut"];
const OPEN = new Set(["submitted", "under_review"]);

export function ApplicationDetail() {
  const { applicationId = "" } = useParams();
  const { can, role } = useAuth();
  if (roleGroup(role) === "applicant") return <Navigate to={`/my-applications/${applicationId}`} replace />;
  if (!can("applications.view")) return <Forbidden />;
  return <ApplicationDetailBody applicationId={applicationId} />;
}

function ApplicationDetailBody({ applicationId }: { applicationId: string }) {
  const [editing, setEditing] = useState<{ person: Person; check: CheckOut } | null>(null);
  const query = useQuery({
    queryKey: ["application", applicationId],
    queryFn: async () =>
      unwrap(await api.GET("/api/v1/applications/{application_id}", { params: { path: { application_id: applicationId } } })),
  });
  if (query.isPending) return <Spinner />;
  if (query.isError) return <LoadError error={query.error} thing="application" onRetry={() => void query.refetch()} />;
  const a = query.data;
  const lead = a.people.find((p) => p.kind === "lead");
  const canRecord = a.can_review && OPEN.has(a.status);
  return (
    <div className="space-y-4">
      <PageHeader back="/applications" title={lead?.full_name ?? "Application"} subtitle={`${a.property_address} · applied ${formatDate(a.created_at)}`} badge={<StatusBadge status={a.status} />} />
      <Card><Steps label="Progress" steps={staffSteps(a)} /></Card>
      <div className="grid items-start gap-4 md:grid-cols-2">
        <DecisionPanel application={a} />
        <ApplicationSummary application={a} />
      </div>
      <h2 className="text-base font-semibold text-navy">People and checks</h2>
      <div className="grid items-start gap-4 md:grid-cols-2">
        {a.people.map((person) => (
          <PersonCard key={person.id} person={person} canRecord={canRecord} onRecord={(check) => setEditing({ person, check })} />
        ))}
      </div>
      {editing && <CheckDialog applicationId={a.id} person={editing.person} check={editing.check} onClose={() => setEditing(null)} />}
    </div>
  );
}

const VIEWING_STATUS: Record<NonNullable<ApplicationOut["viewing"]>["status"], string> = {
  requested: "Requested",
  scheduled: "Booked",
  attended: "Attended",
  no_show: "No-show",
};

/** Spec 2026-12-16 viewings, 4.5: "14 Jan 2027, 10:30 - Attended", "Requested" or "No viewing". */
export function viewingSummary(viewing: ApplicationOut["viewing"]): string {
  if (!viewing) return "No viewing";
  if (!viewing.starts_at) return VIEWING_STATUS[viewing.status];
  return `${formatDateTime(viewing.starts_at)} - ${VIEWING_STATUS[viewing.status]}`;
}

export function ApplicationSummary({ application: a }: { application: ApplicationOut }) {
  return (
    <Card title="Application">
      <KeyValue
        rows={[
          { label: "Listing", value: a.headline },
          { label: "Move-in date", value: formatDate(a.move_in_date) },
          { label: "Children", value: String(a.children_count) },
          { label: "Pets", value: a.has_pets ? `Yes${a.pets_detail ? ` - ${a.pets_detail}` : ""}` : "No" },
          { label: "Viewing", value: viewingSummary(a.viewing) },
        ]}
      />
      {a.viewing?.note && (
        <div className="mt-3">
          <p className="text-sm text-body">Viewing note</p>
          <p className="whitespace-pre-line text-sm text-navy">{a.viewing.note}</p>
        </div>
      )}
      {a.message && (
        <div className="mt-3">
          <p className="text-sm text-body">Message</p>
          <p className="whitespace-pre-line text-sm text-navy">{a.message}</p>
        </div>
      )}
    </Card>
  );
}

function PersonCard({ person, canRecord, onRecord }: { person: Person; canRecord: boolean; onRecord: (check: CheckOut) => void }) {
  const headingId = useId();
  return (
    <section aria-labelledby={headingId} className="rounded-card border border-line bg-white p-4">
      <div className="mb-2 flex flex-wrap items-center justify-between gap-2">
        <h3 id={headingId} className="text-base font-semibold text-navy">{person.full_name}</h3>
        <Badge tone="gray">{label(PERSON_KIND_LABELS, person.kind)}</Badge>
      </div>
      <KeyValue
        rows={[
          { label: "Email", value: person.email ?? "-" },
          ...(person.kind === "occupier"
            ? []
            : [
                { label: "Employment", value: label(EMPLOYMENT_STATUS_LABELS, person.employment_status) },
                { label: "Annual income", value: person.annual_income_pence != null ? `${formatMoney(person.annual_income_pence)} a year` : "-" },
              ]),
        ]}
      />
      {person.checks.length > 0 && (
        <ul className="mt-3 space-y-3">
          {person.checks.map((check) => (
            <li key={check.check_type_key} className="rounded-xl bg-surface/60 p-3">
              <div className="flex flex-wrap items-center gap-2">
                <span className="flex-1 text-sm font-semibold text-navy">{check.name}</span>
                {check.required ? <Badge tone="blue">Required</Badge> : <span className="text-xs text-body">Optional</span>}
                <StatusBadge status={check.status} />
              </div>
              {check.checked_at && (
                <p className="mt-1 text-xs text-body">Checked by {check.checked_by_name ?? "a staff member"} on {formatDate(check.checked_at)}</p>
              )}
              {check.follow_up_on && <p className="mt-1 text-xs font-semibold text-warning">Follow up by {formatDate(check.follow_up_on)}</p>}
              {check.note && <p className="mt-1 whitespace-pre-line text-xs text-navy">{check.note}</p>}
              {canRecord && (
                <Button
                  variant="secondary"
                  className="mt-2 w-full md:w-auto"
                  aria-label={`Record ${check.name} result for ${person.full_name}`}
                  onClick={() => onRecord(check)}
                >
                  Record result
                </Button>
              )}
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
