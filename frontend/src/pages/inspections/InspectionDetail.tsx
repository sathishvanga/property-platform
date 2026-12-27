import { useInfiniteQuery, useMutation, useQuery } from "@tanstack/react-query";
import { useEffect, useId, useRef, useState, type RefObject } from "react";
import { Link, useParams } from "react-router-dom";
import { api } from "@/api/client";
import { fieldErrors, unwrap } from "@/api/errors";
import { useSelfManaged } from "@/auth/workspace";
import { formatDate, todayIso } from "@/lib/format";
import { Button, Card, Dialog, FormError, LoadError, PageHeader, Spinner, TAP_TARGET } from "@/ui";
import { CommentBox } from "./CommentBox";
import { FollowUpList } from "./FollowUps";
import { InspectionTimeline } from "./InspectionTimeline";
import { InspectionStatusBadge } from "./InspectionsList";
import { NOTICE_NOTE, VisitFields, visitProblems } from "./InspectionNew";
import { ACKNOWLEDGE_MEANING, REPLIES, agentWord, hhmm, purposeText, visitText } from "./labels";
import { NoteDialog } from "./NoteDialog";
import { inspectionKey, type Inspection, useRefreshInspections } from "./queries";

type Refresh = () => Promise<void>;

function useInspection(id: string) {
  return useQuery({
    queryKey: inspectionKey(id),
    queryFn: async () => unwrap(await api.GET("/api/v1/inspections/{inspection_id}", { params: { path: { inspection_id: id } } })),
  });
}

/** "The details of this inspection were removed under the retention policy on {date}." */
export function PurgedNote({ purgedAt }: { purgedAt: string }) {
  return (
    <div role="note" className="rounded-card border border-line bg-surface p-4 text-sm text-body">
      {`The details of this inspection were removed under the retention policy on ${formatDate(purgedAt)}. The reference, dates and status are kept.`}
    </div>
  );
}

function RescheduleDialog({ inspection, onClose, onDone }: { inspection: Inspection; onClose: () => void; onDone: Refresh }) {
  const [visit, setVisit] = useState({
    date: inspection.planned_on ?? "",
    from: hhmm(inspection.time_from),
    to: hhmm(inspection.time_to),
    message: inspection.notice_message,
  });
  const [problems, setProblems] = useState<Record<string, string | undefined>>({});
  // The tenants hear of the visit only through a tenancy.
  const untold = !inspection.tenancy_id;
  const message = untold ? "" : visit.message;
  const save = useMutation({
    mutationFn: async () =>
      unwrap(
        await api.POST("/api/v1/inspections/{inspection_id}/schedule", {
          params: { path: { inspection_id: inspection.id } },
          body: { planned_on: visit.date, time_from: visit.from || null, time_to: visit.to || null, notice_message: message },
        }),
      ),
    onSuccess: async () => {
      onClose();
      await onDone();
    },
  });
  const errors = { ...fieldErrors(save.error), ...Object.fromEntries(Object.entries(problems).filter(([, v]) => v)) };
  return (
    <Dialog open form title="Change date" onClose={onClose}>
      <form
        noValidate
        className="space-y-3"
        onSubmit={(e) => {
          e.preventDefault();
          const found = visitProblems({ ...visit, message });
          if (visit.date && visit.date < todayIso()) found.planned_on = "This visit date has passed";
          setProblems(found);
          if (Object.values(found).every((v) => !v)) save.mutate();
        }}
      >
        <VisitFields date={visit.date} from={visit.from} to={visit.to} message={visit.message} onChange={(c) => setVisit((v) => ({ ...v, ...c }))} errors={errors} past={false} untold={untold} />
        <p role="note" className="text-xs text-body">{NOTICE_NOTE}</p>
        <FormError error={Object.keys(fieldErrors(save.error)).length ? null : save.error} fallback="Could not change the date" />
        <div className="flex justify-end gap-2">
          <Button type="button" variant="secondary" onClick={onClose}>
            Cancel
          </Button>
          <Button type="submit" loading={save.isPending}>
            Save new date
          </Button>
        </div>
      </form>
    </Dialog>
  );
}

type Action = "reschedule" | "cancel" | "missed" | "decline" | null;

function useAction(inspection: Inspection, path: "cancel" | "missed" | "decline", done: () => void, refresh: Refresh) {
  return useMutation({
    mutationFn: async (reason: string) =>
      unwrap(
        await api.POST(`/api/v1/inspections/{inspection_id}/${path}`, {
          params: { path: { inspection_id: inspection.id } },
          body: { reason },
        }),
      ),
    onSuccess: async () => {
      done();
      await refresh();
    },
  });
}

function Header({ inspection, statusRef, onChange }: { inspection: Inspection; statusRef: RefObject<HTMLDivElement>; onChange: Refresh }) {
  const [action, setAction] = useState<Action>(null);
  const close = () => setAction(null);
  const cancel = useAction(inspection, "cancel", close, onChange);
  const missed = useAction(inspection, "missed", close, onChange);
  const decline = useAction(inspection, "decline", close, onChange);
  // Closing by hand also forgets a refused attempt, so its error does not come back.
  const dismiss = () => {
    close();
    cancel.reset();
    missed.reset();
    decline.reset();
  };
  const manage = inspection.level === "manage";
  const toggle = useMutation({
    mutationFn: async (enabled: boolean) =>
      unwrap(
        await api.PATCH("/api/v1/inspections/{inspection_id}", {
          params: { path: { inspection_id: inspection.id } },
          body: { tenant_comments_enabled: enabled },
        }),
      ),
    onSuccess: onChange,
  });
  const live = !inspection.purged;
  return (
    <Card>
      <div ref={statusRef} tabIndex={-1} role="status" className="flex flex-wrap items-center gap-2 outline-none">
        <InspectionStatusBadge status={inspection.status} />
        <span className="text-sm font-semibold text-navy">{purposeText(inspection.purpose, inspection.purpose_label)}</span>
      </div>
      <dl className="mt-3 space-y-1 text-sm text-body">
        <div>
          <dt className="sr-only">Address</dt>
          <dd className="font-semibold text-navy">{inspection.address}</dd>
        </div>
        {inspection.tenancy_id && inspection.level !== "tenant" && (
          <div>
            <dt className="sr-only">Tenancy</dt>
            <dd>
              <Link className={`${TAP_TARGET} font-semibold text-primary`} to={`/tenancies/${inspection.tenancy_id}`}>
                View tenancy
              </Link>
            </dd>
          </div>
        )}
        {inspection.planned_on && (
          <div>
            <dt className="sr-only">Visit</dt>
            <dd>{`Planned for ${visitText(inspection)}`}</dd>
          </div>
        )}
        {inspection.scheduled_by_label && (
          <div>
            <dt className="sr-only">Arranged by</dt>
            <dd>{`Arranged by ${inspection.scheduled_by_label}`}</dd>
          </div>
        )}
        {inspection.closed_reason && (
          <div>
            <dt className="sr-only">Reason</dt>
            <dd>{`Reason: ${inspection.closed_reason}`}</dd>
          </div>
        )}
      </dl>
      {manage && live && (
        <div className="mt-3 flex flex-wrap gap-2">
          {inspection.can_schedule && inspection.status === "scheduled" && (
            <Button variant="secondary" onClick={() => setAction("reschedule")}>
              Change date
            </Button>
          )}
          {inspection.can_cancel && (
            <Button variant="secondary" onClick={() => setAction("cancel")}>
              Cancel visit
            </Button>
          )}
          {inspection.can_mark_missed && (
            <Button variant="secondary" onClick={() => setAction("missed")}>
              Did not go ahead
            </Button>
          )}
        </div>
      )}
      {manage && live && (
        <div className="mt-3 flex items-center gap-3 text-sm">
          <span id="comments-label" className="font-semibold text-navy">Tenant comments</span>
          <button
            type="button"
            role="switch"
            aria-checked={inspection.tenant_comments_enabled}
            aria-labelledby="comments-label"
            disabled={toggle.isPending}
            onClick={() => toggle.mutate(!inspection.tenant_comments_enabled)}
            className="min-h-11 rounded-xl px-3 font-semibold text-primary ring-1 ring-line"
          >
            {inspection.tenant_comments_enabled ? "On" : "Off"}
          </button>
          <FormError error={toggle.error} fallback="Could not change the setting" />
        </div>
      )}
      {inspection.request && (
        <div className="mt-4 rounded-xl bg-surface p-3 text-sm text-body">
          <p className="font-semibold text-navy">
            {`Requested by ${inspection.request.requested_by_me ? "you" : inspection.request.requested_by_name} on ${formatDate(inspection.created_at)}`}
          </p>
          {inspection.request.preferred_on && <p>{`Preferred date: ${formatDate(inspection.request.preferred_on)}`}</p>}
          {inspection.request.note && <p className="whitespace-pre-wrap break-words">{inspection.request.note}</p>}
          {manage && live && inspection.status === "requested" && (
            <div className="mt-2 flex flex-wrap gap-2">
              <Link to={`/inspections/new?request=${inspection.id}`} className="inline-flex h-11 items-center rounded-xl bg-primary px-4 text-sm font-semibold text-white">
                Schedule
              </Link>
              {inspection.can_decline && (
                <Button variant="secondary" onClick={() => setAction("decline")}>
                  Decline
                </Button>
              )}
            </div>
          )}
        </div>
      )}
      {action === "reschedule" && <RescheduleDialog inspection={inspection} onClose={close} onDone={onChange} />}
      {action === "cancel" && (
        <NoteDialog title="Cancel visit" label="Reason (tenants will see this)" submitLabel="Cancel visit" field="reason" required saving={cancel.isPending} error={cancel.error} onSave={(r) => cancel.mutate(r)} onClose={dismiss} />
      )}
      {action === "missed" && (
        <NoteDialog
          title="Did not go ahead"
          label="What happened?"
          submitLabel="Record"
          field="reason"
          required
          note="Only you and the landlords will see this"
          saving={missed.isPending}
          error={missed.error}
          onSave={(r) => missed.mutate(r)}
          onClose={dismiss}
        />
      )}
      {action === "decline" && (
        <NoteDialog title="Decline request" label="Why are you declining?" submitLabel="Decline request" field="reason" required saving={decline.isPending} error={decline.error} onSave={(r) => decline.mutate(r)} onClose={dismiss} />
      )}
    </Card>
  );
}

function TenantReplies({ inspection }: { inspection: Inspection }) {
  if (inspection.status !== "scheduled" || !inspection.tenancy_id || inspection.tenant_response === null) return null;
  const text =
    inspection.tenant_response === "another_time"
      ? `${REPLIES.another_time}${inspection.tenant_response_note ? `: ${inspection.tenant_response_note}` : ""}`
      : REPLIES[inspection.tenant_response];
  return (
    <Card title="Tenant replies">
      <p className="text-sm text-navy">{text}</p>
      {inspection.tenant_response_at && <p className="text-xs text-body">{formatDate(inspection.tenant_response_at)}</p>}
    </Card>
  );
}

/** What a tenant sees about a proposed visit, and the reply buttons (spec 7.3, D8). */
function TenantNotice({ inspection, onChange }: { inspection: Inspection; onChange: Refresh }) {
  const selfManaged = useSelfManaged();
  const [asking, setAsking] = useState(false);
  const [changing, setChanging] = useState(false);
  const reply = useMutation({
    mutationFn: async (body: { response: "suits" | "another_time"; note: string }) =>
      unwrap(await api.POST("/api/v1/inspections/{inspection_id}/response", { params: { path: { inspection_id: inspection.id } }, body })),
    onSuccess: async () => {
      setAsking(false);
      setChanging(false);
      await onChange();
    },
  });
  if (inspection.status !== "scheduled" || !inspection.planned_on) return null;
  const agent = agentWord(selfManaged, true);
  const when =
    inspection.time_from && inspection.time_to
      ? `on ${formatDate(inspection.planned_on)}, between ${hhmm(inspection.time_from)} and ${hhmm(inspection.time_to)}`
      : `on ${formatDate(inspection.planned_on)}`;
  const replied = inspection.tenant_response && inspection.tenant_response !== "none" && inspection.tenant_response_at;
  return (
    <Card>
      <p className="text-sm font-semibold text-navy">{`${agent} has proposed an inspection visit ${when}.`}</p>
      <p className="mt-1 text-sm text-body">{`Purpose: ${purposeText(inspection.purpose, inspection.purpose_label)}`}</p>
      {inspection.notice_message && (
        <div className="mt-2 text-sm">
          <p className="font-semibold text-navy">{`Message from ${agentWord(selfManaged)}:`}</p>
          <p className="whitespace-pre-wrap break-words text-body">{inspection.notice_message}</p>
        </div>
      )}
      <p className="mt-3 text-xs text-body">This app records the proposed visit and your reply. It does not decide whether a visit can go ahead.</p>
      {inspection.can_reply && replied && !changing ? (
        <div className="mt-3 flex flex-wrap items-center gap-2 text-sm">
          <p role="status">{`You replied: ${REPLIES[inspection.tenant_response ?? "none"]} on ${formatDate(inspection.tenant_response_at ?? "")}`}</p>
          <Button variant="secondary" onClick={() => setChanging(true)}>
            Change reply
          </Button>
        </div>
      ) : (
        inspection.can_reply && (
          <div className="mt-3 flex flex-wrap gap-2">
            <Button loading={reply.isPending && !asking} onClick={() => reply.mutate({ response: "suits", note: "" })}>
              This time suits me
            </Button>
            <Button variant="secondary" onClick={() => setAsking(true)}>
              Ask for another time
            </Button>
          </div>
        )
      )}
      <FormError error={asking ? null : reply.error} fallback="Could not send your reply" />
      {asking && (
        <NoteDialog
          title="Ask for another time"
          label="Which times would suit you better?"
          submitLabel="Send reply"
          field="note"
          required
          missing="Say which times would suit you better"
          saving={reply.isPending}
          error={reply.error}
          onSave={(note) => reply.mutate({ response: "another_time", note })}
          onClose={() => {
            setAsking(false);
            reply.reset();
          }}
        />
      )}
    </Card>
  );
}

function Reports({ inspection, onChange }: { inspection: Inspection; onChange: Refresh }) {
  const reports = useQuery({
    queryKey: [...inspectionKey(inspection.id), "reports"],
    queryFn: async () => unwrap(await api.GET("/api/v1/inspections/{inspection_id}/reports", { params: { path: { inspection_id: inspection.id } } })),
  });
  const acknowledge = useMutation({
    mutationFn: async (version: number) =>
      unwrap(await api.POST("/api/v1/inspections/{inspection_id}/reports/{version}/acknowledge", { params: { path: { inspection_id: inspection.id, version } } })),
    onSuccess: onChange,
  });
  const meaningId = useId();
  const versions = reports.data ?? [];
  const acknowledgeable = (v: (typeof versions)[number]) => inspection.level === "landlord" && !v.my_acknowledgement && !v.purged;
  const canAcknowledge = versions.some(acknowledgeable);
  const manage = inspection.level === "manage";
  const editLabel = versions.length > 0 ? "Publish a correction" : inspection.has_draft ? "Edit draft" : "Write report";
  if (!manage && versions.length === 0) return null;
  return (
    <Card title="Reports">
      {reports.isPending ? (
        <Spinner />
      ) : reports.error ? (
        <LoadError error={reports.error} thing="reports" onRetry={() => void reports.refetch()} />
      ) : versions.length === 0 ? (
        <p className="text-sm text-body">No report published yet</p>
      ) : (
        <ul aria-label="Report versions" className="divide-y divide-surface">
          {versions.map((v) => (
            <li key={v.version} className="flex flex-wrap items-center justify-between gap-2 py-3 text-sm">
              <span>
                <span className="block font-semibold text-navy">{`Version ${v.version}, published ${formatDate(v.published_at)} by ${v.published_by}`}</span>
                {inspection.level !== "tenant" && (
                  <span className="block text-xs text-body">{v.shared_with_tenants_at ? "Shared with tenants" : "Not shared"}</span>
                )}
                {v.my_acknowledgement && <span className="block text-xs text-body">{`You acknowledged this version on ${formatDate(v.my_acknowledgement)}`}</span>}
              </span>
              <span className="flex flex-wrap gap-2">
                <Link className="inline-flex min-h-11 items-center font-semibold text-primary" to={`/inspections/${inspection.id}/reports/${v.version}`}>
                  Read report
                </Link>
                {acknowledgeable(v) && (
                  <Button variant="secondary" aria-describedby={meaningId} loading={acknowledge.isPending && acknowledge.variables === v.version} onClick={() => acknowledge.mutate(v.version)}>
                    Acknowledge
                  </Button>
                )}
              </span>
            </li>
          ))}
        </ul>
      )}
      {canAcknowledge && (
        <p id={meaningId} className="mt-2 text-xs text-body">
          {ACKNOWLEDGE_MEANING}
        </p>
      )}
      <FormError error={acknowledge.error} fallback="Could not acknowledge the report" />
      {manage && inspection.can_edit_report && !inspection.purged && (
        <Link to={`/inspections/${inspection.id}/report`} className="mt-3 inline-flex h-11 items-center rounded-xl bg-primary px-4 text-sm font-semibold text-white">
          {editLabel}
        </Link>
      )}
    </Card>
  );
}

function FollowUpsPanel({ inspection, onChange }: { inspection: Inspection; onChange: Refresh }) {
  const followUps = useQuery({
    queryKey: [...inspectionKey(inspection.id), "follow-ups"],
    queryFn: async () => unwrap(await api.GET("/api/v1/inspections/{inspection_id}/follow-ups", { params: { path: { inspection_id: inspection.id } } })),
  });
  const items = followUps.data ?? [];
  if (items.length === 0) return null;
  return (
    <Card title="Follow-ups">
      <FollowUpList items={items} manage={inspection.level === "manage" && !inspection.purged} onDone={onChange} />
    </Card>
  );
}

/** One inspection (spec 8b, section 11), as the managing side, a landlord or a tenant sees it. */
export function InspectionDetail() {
  const { inspectionId = "" } = useParams();
  const inspection = useInspection(inspectionId);
  const refresh = useRefreshInspections();
  const updates = useInfiniteQuery({
    queryKey: [...inspectionKey(inspectionId), "updates"],
    initialPageParam: null as string | null,
    queryFn: async ({ pageParam }) =>
      unwrap(
        await api.GET("/api/v1/inspections/{inspection_id}/updates", {
          params: { path: { inspection_id: inspectionId }, query: { cursor: pageParam ?? undefined, limit: 50 } },
        }),
      ),
    getNextPageParam: (last) => last.next_cursor ?? null,
  });
  const statusRef = useRef<HTMLDivElement>(null);
  const status = inspection.data?.status;
  const previous = useRef(status);
  // An action that changes the status closes its dialog and can drop focus: put it at the status.
  // A background refetch leaves focus where it is (the 8a ruling).
  useEffect(() => {
    const lost = !document.activeElement || document.activeElement === document.body;
    if (previous.current !== undefined && status !== previous.current && lost) statusRef.current?.focus();
    previous.current = status;
  }, [status]);
  if (inspection.isPending) return <Spinner />;
  if (inspection.error) return <LoadError error={inspection.error} thing="inspection" onRetry={() => void inspection.refetch()} />;
  const i = inspection.data;
  const after = async () => {
    await refresh(i.id);
  };
  const ended = i.level === "tenant" && i.tenancy_status !== null && i.tenancy_status !== "active";
  return (
    <div className="space-y-4">
      <PageHeader title={`${i.reference} · ${purposeText(i.purpose, i.purpose_label)}`} back="/inspections" />
      {i.purged_at && <PurgedNote purgedAt={i.purged_at} />}
      {i.level === "tenant" && !i.purged && <TenantNotice inspection={i} onChange={after} />}
      <Header inspection={i} statusRef={statusRef} onChange={after} />
      {ended && (
        <div role="note" className="rounded-card border border-line bg-surface p-4 text-sm text-body">
          This tenancy has ended. You can still read the shared reports.
        </div>
      )}
      {i.level !== "tenant" && <TenantReplies inspection={i} />}
      <Reports inspection={i} onChange={after} />
      {i.level !== "tenant" && <FollowUpsPanel inspection={i} onChange={after} />}
      {updates.isPending ? (
        <Spinner />
      ) : updates.error ? (
        <LoadError error={updates.error} thing="timeline" onRetry={() => void updates.refetch()} />
      ) : (
        <InspectionTimeline updates={(updates.data?.pages ?? []).flatMap((p) => p.items)} />
      )}
      {updates.hasNextPage && (
        <Button variant="secondary" className="w-full" loading={updates.isFetchingNextPage} onClick={() => void updates.fetchNextPage()}>
          Load more
        </Button>
      )}
      {i.can_comment && !i.purged && <CommentBox inspectionId={i.id} level={i.level} onPosted={after} />}
    </div>
  );
}
