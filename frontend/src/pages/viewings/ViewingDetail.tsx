import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { Navigate, useParams } from "react-router-dom";
import { api } from "@/api/client";
import type { components } from "@/api/schema";
import { unwrap } from "@/api/errors";
import { useAuth } from "@/auth/AuthProvider";
import { roleGroup } from "@/layout/nav";
import { formatDate, formatDateTime } from "@/lib/format";
import { Button, Card, KeyValue, LoadError, PageHeader, Spinner } from "@/ui";
import { Forbidden } from "../Forbidden";
import { DAY_PART_LABELS, STAFF_CANCEL_REASON_LABELS, ViewingStatus, bookedTime } from "./labels";
import { CancelDialog, OutcomeDialog, ScheduleDialog } from "./ViewingDialogs";

type ViewingOut = components["schemas"]["ViewingOut"];
type Open = "schedule" | "cancel" | "outcome" | null;

export function ViewingDetail() {
  const { viewingId = "" } = useParams();
  const { can, role } = useAuth();
  if (roleGroup(role) === "applicant") return <Navigate to="/my-viewings" replace />;
  if (!can("viewings.view")) return <Forbidden />;
  return <ViewingDetailBody viewingId={viewingId} />;
}

function ViewingDetailBody({ viewingId }: { viewingId: string }) {
  const { can } = useAuth();
  const [open, setOpen] = useState<Open>(null);
  const query = useQuery({
    queryKey: ["viewing", viewingId],
    queryFn: async () => unwrap(await api.GET("/api/v1/viewings/{viewing_id}", { params: { path: { viewing_id: viewingId } } })),
  });
  if (query.isPending) return <Spinner />;
  if (query.isError) return <LoadError error={query.error} thing="viewing" />;
  const v = query.data;
  const outcomeNeeded = v.status === "scheduled" && v.can_record_outcome;
  const actions = (
    <>
      {v.can_schedule && <Button onClick={() => setOpen("schedule")}>{v.status === "scheduled" ? "Move viewing" : "Offer a time"}</Button>}
      {v.can_record_outcome && <Button variant="secondary" onClick={() => setOpen("outcome")}>Record outcome</Button>}
      {v.can_cancel && <Button variant="destructive" onClick={() => setOpen("cancel")}>Cancel viewing</Button>}
    </>
  );
  return (
    <div className="space-y-4">
      <PageHeader
        back={can("viewings.manage") ? "/viewings" : `/properties/${v.property_id}`}
        title={v.requester.name}
        subtitle={`${v.headline} · ${v.address}`}
        actions={v.can_schedule || v.can_cancel || v.can_record_outcome ? actions : undefined}
      />
      <ViewingStatus status={v.status} audience="staff" confirmed={v.applicant_confirmed_at !== null} outcomeNeeded={outcomeNeeded} />
      <div className="grid gap-4 md:grid-cols-2">
        <RequestCard viewing={v} />
        <BookingCard viewing={v} />
      </div>
      {open === "schedule" && <ScheduleDialog viewing={v} onClose={() => setOpen(null)} />}
      {open === "cancel" && <CancelDialog viewing={v} onClose={() => setOpen(null)} />}
      {open === "outcome" && <OutcomeDialog viewing={v} onClose={() => setOpen(null)} />}
    </div>
  );
}

function RequestCard({ viewing: v }: { viewing: ViewingOut }) {
  return (
    <Card title="Request">
      <KeyValue
        rows={[
          { label: "Asked on", value: formatDate(v.created_at) },
          ...(v.requester.email ? [{ label: "Email", value: v.requester.email }] : []),
          ...(v.requester.phone ? [{ label: "Phone", value: v.requester.phone }] : []),
        ]}
      />
      <p className="mt-3 text-sm text-body">Preferred times</p>
      <ul className="text-sm font-semibold text-navy">
        {v.preferred_times.map((t) => (
          <li key={`${t.date}-${t.part}`}>{`${formatDate(t.date)}, ${DAY_PART_LABELS[t.part].toLowerCase()}`}</li>
        ))}
      </ul>
      {v.message && (
        <div className="mt-3">
          <p className="text-sm text-body">Message</p>
          <p className="whitespace-pre-line text-sm text-navy">{v.message}</p>
        </div>
      )}
    </Card>
  );
}

function BookingCard({ viewing: v }: { viewing: ViewingOut }) {
  const rows = [
    { label: "Time", value: v.starts_at ? bookedTime(v.starts_at, v.duration_minutes) : "Not booked yet" },
    ...(v.starts_at && v.status === "scheduled" ? [{ label: "Applicant", value: v.applicant_confirmed_at ? "Confirmed" : "Not confirmed yet" }] : []),
    ...(v.arrival_instructions ? [{ label: "Arrival instructions", value: v.arrival_instructions }] : []),
    ...(v.outcome_at ? [{ label: "Outcome recorded", value: formatDateTime(v.outcome_at) }] : []),
    ...(v.cancel_reason ? [{ label: "Cancelled", value: STAFF_CANCEL_REASON_LABELS[v.cancel_reason] }] : []),
  ];
  return (
    <Card title="Booking">
      <KeyValue rows={rows} />
      {v.staff_note && (
        <div className="mt-3">
          <p className="text-sm text-body">Internal note</p>
          <p className="whitespace-pre-line text-sm text-navy">{v.staff_note}</p>
        </div>
      )}
    </Card>
  );
}
