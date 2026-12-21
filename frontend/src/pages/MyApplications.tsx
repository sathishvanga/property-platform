import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useId, useState } from "react";
import { api } from "@/api/client";
import type { components } from "@/api/schema";
import { errorText, unwrap } from "@/api/errors";
import { Navigate } from "react-router-dom";
import { useAuth } from "@/auth/AuthProvider";
import { roleGroup } from "@/layout/nav";
import { formatDate } from "@/lib/format";
import { useCursorList } from "@/lib/useCursorList";
import { Button, Card, Dialog, EmptyState, PageHeader, Spinner, StatusBadge, useToast } from "@/ui";
import { Forbidden } from "./Forbidden";
import { OtherAdvertisers } from "./OtherAdvertisers";

type ApplicationListItem = components["schemas"]["ApplicationListItem"];
const OPEN = new Set(["submitted", "under_review"]);

export function MyApplications() {
  const { can, role } = useAuth();
  if (roleGroup(role) !== "applicant") return <Navigate to="/applications" replace />;
  if (!can("applications.view")) return <Forbidden />;
  return <MyApplicationsBody canWithdraw={can("applications.apply")} />;
}

function Row({ a, canWithdraw, onWithdraw }: { a: ApplicationListItem; canWithdraw: boolean; onWithdraw: () => void }) {
  const titleId = useId();
  return (
    <li aria-labelledby={titleId} className="flex flex-col gap-2 py-3 md:flex-row md:items-center">
      <div className="min-w-0 flex-1">
        <p id={titleId} className="truncate text-sm font-semibold text-navy">{a.headline}</p>
        <p className="truncate text-xs text-body">{`${a.property_address} · applied ${formatDate(a.created_at)}`}</p>
        <div className="mt-1"><StatusBadge status={a.status} audience="applicant" /></div>
      </div>
      {canWithdraw && OPEN.has(a.status) && (
        <Button variant="destructive" aria-label={`Withdraw application for ${a.headline}`} onClick={onWithdraw}>Withdraw</Button>
      )}
    </li>
  );
}

function MyApplicationsBody({ canWithdraw }: { canWithdraw: boolean }) {
  const queryClient = useQueryClient();
  const toast = useToast();
  const [toWithdraw, setToWithdraw] = useState<ApplicationListItem | null>(null);
  const list = useCursorList<ApplicationListItem>(["applications", { mine: true }], async (cursor) =>
    unwrap(await api.GET("/api/v1/applications", { params: { query: { cursor: cursor ?? undefined, limit: 25 } } })),
  );
  const withdraw = useMutation({
    mutationFn: async (id: string) =>
      unwrap(await api.POST("/api/v1/applications/{application_id}/withdraw", { params: { path: { application_id: id } } })),
    onSuccess: async () => {
      await queryClient.invalidateQueries({ queryKey: ["applications"] });
      toast.show("Application withdrawn");
    },
    onError: (e) => toast.show(errorText(e, "Could not withdraw the application"), "error"),
    onSettled: () => setToWithdraw(null),
  });
  return (
    <div className="space-y-4">
      <PageHeader title="My applications" />
      <OtherAdvertisers what="applications" />
      {list.isLoading ? (
        <Spinner />
      ) : list.error ? (
        <EmptyState title="Couldn't load your applications" text={errorText(list.error, "Please try again.")} />
      ) : list.items.length === 0 ? (
        <EmptyState title="You haven't applied for any properties yet" text="When an agency shares a property link with you, you can apply from there." />
      ) : (
        <Card>
          <ul className="divide-y divide-surface">
            {list.items.map((a) => (
              <Row key={a.id} a={a} canWithdraw={canWithdraw} onWithdraw={() => setToWithdraw(a)} />
            ))}
          </ul>
          {list.hasMore && (
            <Button variant="secondary" className="mt-3 w-full" loading={list.isLoadingMore} onClick={list.loadMore}>Load more</Button>
          )}
        </Card>
      )}
      <Dialog
        open={toWithdraw !== null}
        title="Withdraw this application?"
        onClose={() => setToWithdraw(null)}
        actions={
          <>
            <Button variant="secondary" onClick={() => setToWithdraw(null)}>Cancel</Button>
            <Button variant="destructive" loading={withdraw.isPending} onClick={() => toWithdraw && withdraw.mutate(toWithdraw.id)}>Withdraw</Button>
          </>
        }
      >
        The agency will stop considering it. You can apply again while the listing is open.
      </Dialog>
    </div>
  );
}
