import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useId, useState } from "react";
import { Navigate } from "react-router-dom";
import { api } from "@/api/client";
import type { components } from "@/api/schema";
import { errorText, unwrap } from "@/api/errors";
import { useAuth } from "@/auth/AuthProvider";
import { roleGroup } from "@/layout/nav";
import { useCursorList } from "@/lib/useCursorList";
import { Button, Card, Dialog, EmptyState, PageHeader, Spinner, useToast } from "@/ui";
import { Forbidden } from "../Forbidden";
import { OtherAdvertisers } from "../OtherAdvertisers";
import { APPLICANT_CANCEL_REASON_LABELS, ViewingStatus, bookedTime } from "./labels";

type ViewingListItem = components["schemas"]["ViewingListItem"];

/** Spec 2026-12-16 viewings, section 8: the applicant's own viewings in the active membership. */
export function MyViewings() {
  const { can, role } = useAuth();
  if (roleGroup(role) !== "applicant") return <Navigate to={roleGroup(role) === "tenant" ? "/home" : "/viewings"} replace />;
  if (!can("viewings.view")) return <Forbidden />;
  return <MyViewingsBody />;
}

function Row({ v, onConfirm, onCancel, confirming }: { v: ViewingListItem; onConfirm: () => void; onCancel: () => void; confirming: boolean }) {
  const titleId = useId();
  return (
    <li aria-labelledby={titleId} className="flex flex-col gap-2 py-3 md:flex-row md:items-start">
      <div className="min-w-0 flex-1 space-y-1">
        <p id={titleId} className="truncate text-sm font-semibold text-navy">{v.headline}</p>
        <p className="text-xs text-body">{v.address}</p>
        <ViewingStatus status={v.status} audience="applicant" confirmed={v.applicant_confirmed} />
        {v.starts_at && v.status !== "cancelled" && <p className="text-sm text-navy">{bookedTime(v.starts_at, v.duration_minutes)}</p>}
        {v.status === "scheduled" && v.arrival_instructions && <p className="whitespace-pre-line text-xs text-body">{v.arrival_instructions}</p>}
        {v.cancel_reason && <p className="text-xs text-body">{APPLICANT_CANCEL_REASON_LABELS[v.cancel_reason]}</p>}
      </div>
      <div className="flex flex-col gap-2 md:flex-row">
        {v.can_confirm && (
          <Button aria-label={`Confirm I can attend the viewing of ${v.headline}`} loading={confirming} onClick={onConfirm}>Confirm I can attend</Button>
        )}
        {v.can_cancel && (
          <Button variant="destructive" aria-label={`Cancel the viewing of ${v.headline}`} onClick={onCancel}>Cancel viewing</Button>
        )}
      </div>
    </li>
  );
}

function MyViewingsBody() {
  const queryClient = useQueryClient();
  const toast = useToast();
  const [toCancel, setToCancel] = useState<ViewingListItem | null>(null);
  const list = useCursorList<ViewingListItem>(["viewings", { mine: true }], async (cursor) =>
    unwrap(await api.GET("/api/v1/viewings", { params: { query: { cursor: cursor ?? undefined, limit: 25 } } })),
  );
  const done = async (message: string) => {
    await Promise.all([
      queryClient.invalidateQueries({ queryKey: ["viewings"] }),
      queryClient.invalidateQueries({ queryKey: ["application"] }), // its Viewing row
    ]);
    toast.show(message);
  };
  // A refusal (usually 409: the viewing changed meanwhile) reloads the list so the buttons match.
  const refused = (fallback: string) => (e: Error) => {
    toast.show(errorText(e, fallback), "error");
    void queryClient.invalidateQueries({ queryKey: ["viewings"] });
  };
  const confirm = useMutation({
    mutationFn: async (id: string) =>
      unwrap(await api.POST("/api/v1/viewings/{viewing_id}/confirm", { params: { path: { viewing_id: id } } })),
    onSuccess: () => done("Viewing confirmed"),
    onError: refused("Could not confirm the viewing"),
  });
  const cancel = useMutation({
    mutationFn: async (id: string) =>
      unwrap(
        await api.POST("/api/v1/viewings/{viewing_id}/cancel", {
          params: { path: { viewing_id: id } },
          body: { reason: "applicant_cancelled" },
        }),
      ),
    onSuccess: () => done("Viewing cancelled"),
    onError: refused("Could not cancel the viewing"),
    onSettled: () => setToCancel(null),
  });
  return (
    <div className="space-y-4">
      <PageHeader title="My viewings" />
      <OtherAdvertisers what="viewings" />
      {list.isLoading ? (
        <Spinner />
      ) : list.error ? (
        <EmptyState title="Couldn't load your viewings" text={errorText(list.error, "Please try again.")} action={<Button onClick={list.refetch}>Retry</Button>} />
      ) : list.items.length === 0 ? (
        <EmptyState title="You haven't asked to view any properties yet" text="Open a listing and choose Request a viewing to ask the agent or landlord for a time." />
      ) : (
        <Card>
          <ul className="divide-y divide-surface">
            {list.items.map((v) => (
              <Row
                key={v.id}
                v={v}
                confirming={confirm.isPending && confirm.variables === v.id}
                onConfirm={() => confirm.mutate(v.id)}
                onCancel={() => setToCancel(v)}
              />
            ))}
          </ul>
          {list.hasMore && (
            <Button variant="secondary" className="mt-3 w-full" loading={list.isLoadingMore} onClick={list.loadMore}>Load more</Button>
          )}
        </Card>
      )}
      <Dialog
        open={toCancel !== null}
        title="Cancel this viewing?"
        onClose={() => setToCancel(null)}
        actions={
          <>
            <Button variant="secondary" onClick={() => setToCancel(null)}>Keep it</Button>
            <Button variant="destructive" loading={cancel.isPending} onClick={() => toCancel && cancel.mutate(toCancel.id)}>Cancel viewing</Button>
          </>
        }
      >
        The agent or landlord will see that you cancelled. You can ask for another viewing while the listing is open.
      </Dialog>
    </div>
  );
}
