import { useInfiniteQuery, useMutation, useQuery } from "@tanstack/react-query";
import { useRef, useState, type RefObject } from "react";
import { useParams } from "react-router-dom";
import { api } from "@/api/client";
import { fieldErrors, unwrap } from "@/api/errors";
import { useAuth } from "@/auth/AuthProvider";
import { useSelfManaged } from "@/auth/workspace";
import { formatDate } from "@/lib/format";
import { Button, Card, DateField, Dialog, FormError, KeyValue, LoadError, PageHeader, SelectField, Spinner, TextArea } from "@/ui";
import { ChoiceDialog } from "../cases/ChoiceDialog";
import { FileGallery } from "../cases/FileGallery";
import { MAX_TEXT, OUTCOMES, complaintCategories, complaintStatusLabel, options } from "../cases/labels";
import { TextDialog } from "../cases/TextDialog";
import { ComplaintComposer } from "./ComplaintComposer";
import { ComplaintBadges } from "./ComplaintsList";
import { ComplaintTimeline } from "./ComplaintTimeline";
import { complaintKey, isFull, type Complaint, type ComplaintSummary, type ComplaintUpdate, useRefreshComplaints } from "./queries";

type Edit = "handler" | "deadline" | "escalate" | "close" | null;

function SummaryCard({ c }: { c: ComplaintSummary }) {
  const categories = complaintCategories(useSelfManaged());
  return (
    <div className="space-y-4">
      <PageHeader title={`Complaint ${c.reference}`} subtitle={c.address} back="/complaints" />
      <Card>
        <KeyValue
          rows={[
            { label: "Reference", value: c.reference },
            { label: "Category", value: categories[c.category] ?? c.category },
            { label: "Status", value: complaintStatusLabel(c.status) },
            { label: "Received", value: formatDate(c.received_on) },
            { label: "Response due", value: c.response_due_on ? formatDate(c.response_due_on) : "No deadline set" },
            { label: "Overdue", value: c.overdue ? "Yes" : "No" },
            { label: "Outcome", value: c.outcome ? OUTCOMES[c.outcome] : "Not closed" },
            { label: "Closed", value: c.closed_at ? formatDate(c.closed_at) : "Not closed" },
          ]}
        />
        <p className="mt-3 text-sm text-body">Complaint details are kept confidential between the tenant and the agency.</p>
      </Card>
    </div>
  );
}

function CloseDialog({ complaint, onDone, onClose }: { complaint: Complaint; onDone: () => Promise<void>; onClose: () => void }) {
  const [outcome, setOutcome] = useState("");
  const [response, setResponse] = useState("");
  const [problems, setProblems] = useState<Record<string, string | undefined>>({});
  const close = useMutation({
    mutationFn: async () =>
      unwrap(
        await api.POST("/api/v1/complaints/{complaint_id}/close", {
          params: { path: { complaint_id: complaint.id } },
          body: { outcome, final_response: response, file_ids: [] },
        }),
      ),
    onSuccess: onDone,
  });
  const server = fieldErrors(close.error);
  return (
    <Dialog open form title="Close complaint" onClose={onClose}>
      <form
        noValidate
        className="space-y-3"
        onSubmit={(e) => {
          e.preventDefault();
          const found = {
            outcome: outcome ? undefined : "Choose an outcome",
            final_response: response.trim() ? undefined : "Write the final response to the tenant",
          };
          setProblems(found);
          if (!found.outcome && !found.final_response) close.mutate();
        }}
      >
        <SelectField label="Outcome" name="outcome" value={outcome} onChange={setOutcome} options={[{ value: "", label: "Select an outcome" }, ...options(OUTCOMES)]} required error={problems.outcome ?? server.outcome} />
        <TextArea label="Final response to the tenant" name="final_response" value={response} onChange={setResponse} maxLength={MAX_TEXT} rows={4} required error={problems.final_response ?? server.final_response} />
        <FormError error={server.outcome || server.final_response ? null : close.error} fallback="Could not close the complaint" />
        <div className="flex justify-end gap-2">
          <Button type="button" variant="secondary" onClick={onClose}>
            Cancel
          </Button>
          <Button type="submit" loading={close.isPending}>
            Close complaint
          </Button>
        </div>
      </form>
    </Dialog>
  );
}

function DeadlineDialog({ complaint, saving, error, onSave, onClose }: { complaint: Complaint; saving: boolean; error: unknown; onSave: (v: string | null) => void; onClose: () => void }) {
  const [due, setDue] = useState(complaint.response_due_on ?? "");
  return (
    <Dialog open form title="Change response deadline" onClose={onClose}>
      <form
        className="space-y-3"
        onSubmit={(e) => {
          e.preventDefault();
          onSave(due || null);
        }}
      >
        <DateField label="Response due" name="response_due_on" value={due} onChange={setDue} min={complaint.received_on} hint="Leave empty for no deadline." error={fieldErrors(error).response_due_on} />
        <FormError error={fieldErrors(error).response_due_on ? null : error} fallback="Could not save the change" />
        <div className="flex justify-end gap-2">
          <Button type="button" variant="secondary" onClick={onClose}>
            Cancel
          </Button>
          <Button type="submit" loading={saving}>
            Save
          </Button>
        </div>
      </form>
    </Dialog>
  );
}

function ManageHeader({ c, onChanged, statusRef }: { c: Complaint; onChanged: () => Promise<void>; statusRef: RefObject<HTMLDivElement> }) {
  const [editing, setEditing] = useState<Edit>(null);
  const handlers = useQuery({
    queryKey: ["handlers", "complaints"],
    enabled: editing === "handler",
    queryFn: async () => unwrap(await api.GET("/api/v1/handlers", { params: { query: { for: "complaints" } } })),
  });
  const done = async () => {
    setEditing(null);
    await onChanged();
  };
  // Closing hides the composer and the actions: after this user's own close, focus moves to the status region.
  const closed = async () => {
    await done();
    statusRef.current?.focus();
  };
  const patch = useMutation({
    mutationFn: async (body: { handler_user_id?: string | null; response_due_on?: string | null }) =>
      unwrap(await api.PATCH("/api/v1/complaints/{complaint_id}", { params: { path: { complaint_id: c.id } }, body })),
    onSuccess: done,
  });
  const status = useMutation({
    mutationFn: async (body: { status: "acknowledged" | "under_investigation" | "escalated"; note?: string }) =>
      unwrap(await api.POST("/api/v1/complaints/{complaint_id}/status", { params: { path: { complaint_id: c.id } }, body: { status: body.status, note: body.note ?? "" } })),
    onSuccess: done,
  });
  const close = () => {
    setEditing(null);
    patch.reset();
    status.reset();
  };
  const open = c.status !== "closed";
  return (
    <>
      <dl className="mt-3 space-y-1 text-sm text-body">
        <div className="flex items-center gap-2">
          <dt className="sr-only">Response due</dt>
          <dd>{c.response_due_on ? `Response due ${formatDate(c.response_due_on)}` : "No deadline set"}</dd>
          {open && (
            <button type="button" className="min-h-11 text-sm font-semibold text-primary" aria-label="Change response deadline" onClick={() => setEditing("deadline")}>
              Change
            </button>
          )}
        </div>
        <div className="flex items-center gap-2">
          <dt className="sr-only">Handler</dt>
          <dd>{c.handler_name ? `Handler: ${c.handler_name}` : "Unassigned"}</dd>
          {open && (
            <button type="button" className="min-h-11 text-sm font-semibold text-primary" aria-label="Change handler" onClick={() => setEditing("handler")}>
              Change
            </button>
          )}
        </div>
      </dl>
      {open && (
        <div className="mt-3 flex flex-wrap gap-2">
          {c.status === "submitted" && (
            <Button variant="secondary" loading={status.isPending && status.variables?.status === "acknowledged"} onClick={() => status.mutate({ status: "acknowledged" })}>
              Acknowledge
            </Button>
          )}
          {(c.status === "submitted" || c.status === "acknowledged") && (
            <Button variant="secondary" loading={status.isPending && status.variables?.status === "under_investigation"} onClick={() => status.mutate({ status: "under_investigation" })}>
              Start investigation
            </Button>
          )}
          {c.status !== "escalated" && (
            <Button variant="secondary" onClick={() => setEditing("escalate")}>
              Escalate
            </Button>
          )}
          <Button onClick={() => setEditing("close")}>Close complaint</Button>
        </div>
      )}
      {editing !== "escalate" && status.error ? <FormError error={status.error} fallback="Could not change the status" /> : null}
      {editing === "handler" &&
        (handlers.isPending ? (
          <Spinner />
        ) : (
          <ChoiceDialog
            title="Change handler"
            label="Handler"
            initial={c.handler_user_id ?? ""}
            options={[{ value: "", label: "Unassigned" }, ...(handlers.data ?? []).map((h) => ({ value: h.user_id, label: h.name }))]}
            saving={patch.isPending}
            error={patch.error ?? handlers.error}
            onSave={(v) => patch.mutate({ handler_user_id: v || null })}
            onClose={close}
          />
        ))}
      {editing === "deadline" && <DeadlineDialog complaint={c} saving={patch.isPending} error={patch.error} onSave={(v) => patch.mutate({ response_due_on: v })} onClose={close} />}
      {editing === "escalate" && (
        <TextDialog
          title="Escalate complaint"
          label="Why is this being escalated?"
          submitLabel="Escalate"
          field="note"
          warning="The tenant will see this reason."
          saving={status.isPending}
          error={status.error}
          onSave={(note) => status.mutate({ status: "escalated", note })}
          onClose={close}
        />
      )}
      {editing === "close" && <CloseDialog complaint={c} onDone={closed} onClose={close} />}
    </>
  );
}

function FinalResponse({ updates }: { updates: ComplaintUpdate[] }) {
  const closing = [...updates].reverse().find((u) => u.kind === "closed");
  if (!closing) return null;
  return (
    <section aria-label="Outcome" className="rounded-card border border-primary/30 bg-primary-soft p-4">
      <h2 className="text-base font-semibold text-navy">{`Outcome: ${OUTCOMES[closing.outcome ?? ""] ?? closing.outcome}`}</h2>
      {!closing.blanked && <p className="mt-1 whitespace-pre-wrap break-words text-sm text-navy">{closing.body}</p>}
    </section>
  );
}

function FullView({ c }: { c: Complaint }) {
  const { can } = useAuth();
  const managing = can("complaints.manage");
  const selfManaged = useSelfManaged();
  const categories = complaintCategories(selfManaged);
  const refresh = useRefreshComplaints();
  const updates = useInfiniteQuery({
    queryKey: [...complaintKey(c.id), "updates"],
    initialPageParam: null as string | null,
    queryFn: async ({ pageParam }) =>
      unwrap(
        await api.GET("/api/v1/complaints/{complaint_id}/updates", {
          params: { path: { complaint_id: c.id }, query: { cursor: pageParam ?? undefined, limit: 50 } },
        }),
      ),
    getNextPageParam: (last) => last.next_cursor ?? null,
  });
  // The server never sends internal entries to the complainant; this keeps them out of view even if one arrived.
  const items = (updates.data?.pages ?? []).flatMap((p) => p.items).filter((u) => managing || u.visibility !== "internal");
  const after = () => refresh(c.id);
  // The audience follows the permission; can_manage is false once closed, so it only gates actions and the composer.
  const complainantView = !managing;
  const statusRef = useRef<HTMLDivElement>(null);
  return (
    <div className="space-y-4">
      <PageHeader title={`${c.reference} · ${c.title}`} back="/complaints" />
      {complainantView && c.status === "closed" && <FinalResponse updates={items} />}
      <Card>
        <div ref={statusRef} tabIndex={-1} role="status" className="outline-none">
          <ComplaintBadges status={c.status} overdue={c.overdue} />
        </div>
        <dl className="mt-3 space-y-1 text-sm text-body">
          <div>
            <dt className="sr-only">Category</dt>
            <dd>{categories[c.category] ?? c.category}</dd>
          </div>
          <div>
            <dt className="sr-only">Address</dt>
            <dd className="font-semibold text-navy">{c.address}</dd>
          </div>
          {managing && (
            <div>
              <dt className="sr-only">Complainant</dt>
              <dd>{`Complainant: ${c.complainant.name}`}</dd>
            </div>
          )}
          <div>
            <dt className="sr-only">Received</dt>
            <dd>{`Received ${formatDate(c.received_on)}`}</dd>
          </div>
          {complainantView && (
            <div>
              <dt className="sr-only">Handled by</dt>
              <dd>{selfManaged ? "Being handled by the owner" : "Being handled by your agent"}</dd>
            </div>
          )}
          {complainantView && c.response_due_on && (
            <div>
              <dt className="sr-only">Response due</dt>
              <dd>{`Response due ${formatDate(c.response_due_on)}`}</dd>
            </div>
          )}
        </dl>
        {c.can_manage && <ManageHeader c={c} onChanged={after} statusRef={statusRef} />}
      </Card>
      <Card title="Complaint">
        <p className="whitespace-pre-wrap break-words text-sm text-navy">{c.description}</p>
        <div className="mt-3">
          <FileGallery files={c.files} label="Complaint files" />
        </div>
      </Card>
      {updates.isPending ? (
        <Spinner />
      ) : updates.error ? (
        <LoadError error={updates.error} thing="timeline" onRetry={() => void updates.refetch()} />
      ) : (
        <ComplaintTimeline updates={items} />
      )}
      {updates.hasNextPage && (
        <Button variant="secondary" className="w-full" loading={updates.isFetchingNextPage} onClick={() => void updates.fetchNextPage()}>
          Load more
        </Button>
      )}
      {c.status !== "closed" && (c.can_manage || c.can_comment) && <ComplaintComposer complaint={c} onPosted={after} />}
    </div>
  );
}

/** One complaint (spec 8a, section 11), by audience: the managing side, the complainant, or a landlord
 * who sees a summary only. */
export function ComplaintDetail() {
  const { complaintId = "" } = useParams();
  const complaint = useQuery({
    queryKey: complaintKey(complaintId),
    queryFn: async () => unwrap(await api.GET("/api/v1/complaints/{complaint_id}", { params: { path: { complaint_id: complaintId } } })),
  });
  if (complaint.isPending) return <Spinner />;
  if (complaint.error) return <LoadError error={complaint.error} thing="complaint" onRetry={() => void complaint.refetch()} />;
  const c = complaint.data;
  return isFull(c) ? <FullView c={c} /> : <SummaryCard c={c} />;
}
