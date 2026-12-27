import { useId, useState } from "react";
import { api } from "@/api/client";
import type { components } from "@/api/schema";
import { errorText, unwrap } from "@/api/errors";
import { Link, Navigate } from "react-router-dom";
import { useAuth } from "@/auth/AuthProvider";
import { roleGroup } from "@/layout/nav";
import { formatDate } from "@/lib/format";
import { useCursorList } from "@/lib/useCursorList";
import { Button, Card, EmptyState, PageHeader, Spinner, StatusBadge } from "@/ui";
import { Forbidden } from "./Forbidden";
import { OtherAdvertisers } from "./OtherAdvertisers";
import { WithdrawDialog } from "./WithdrawDialog";

type ApplicationListItem = components["schemas"]["ApplicationListItem"];
const OPEN = new Set(["submitted", "under_review"]);

export function MyApplications() {
  const { can, role } = useAuth();
  if (roleGroup(role) !== "applicant") return <Navigate to={roleGroup(role) === "tenant" ? "/home" : "/applications"} replace />;
  if (!can("applications.view")) return <Forbidden />;
  return <MyApplicationsBody canWithdraw={can("applications.apply")} />;
}

function Row({ a, canWithdraw, onWithdraw }: { a: ApplicationListItem; canWithdraw: boolean; onWithdraw: () => void }) {
  const titleId = useId();
  return (
    <li aria-labelledby={titleId} className="flex flex-col gap-2 py-3 md:flex-row md:items-center">
      <div className="min-w-0 flex-1">
        <Link id={titleId} to={`/my-applications/${a.id}`} className="inline-flex min-h-11 items-center text-sm font-semibold text-primary-dark hover:underline [overflow-wrap:anywhere]">{a.headline}</Link>
        <p className="text-sm text-body">{`${a.property_address} · applied ${formatDate(a.created_at)}`}</p>
        <div className="mt-1"><StatusBadge status={a.status} audience="applicant" /></div>
      </div>
      {canWithdraw && OPEN.has(a.status) && (
        <Button variant="destructive" aria-label={`Withdraw application for ${a.headline}`} onClick={onWithdraw}>Withdraw</Button>
      )}
    </li>
  );
}

function MyApplicationsBody({ canWithdraw }: { canWithdraw: boolean }) {
  const [toWithdraw, setToWithdraw] = useState<ApplicationListItem | null>(null);
  const list = useCursorList<ApplicationListItem>(["applications", { mine: true }], async (cursor) =>
    unwrap(await api.GET("/api/v1/applications", { params: { query: { cursor: cursor ?? undefined, limit: 25 } } })),
  );
  return (
    <div className="space-y-4">
      <PageHeader title="My applications" />
      <OtherAdvertisers what="applications" />
      {list.isLoading ? (
        <Spinner />
      ) : list.error ? (
        <EmptyState title="Couldn't load your applications" text={errorText(list.error, "Please try again.")} action={<Button onClick={list.refetch}>Retry</Button>} />
      ) : list.items.length === 0 ? (
        <EmptyState title="You haven't applied for any properties yet" text="Find a home on the public site and choose Apply. Your applications are followed here." />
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
      {toWithdraw && <WithdrawDialog applicationId={toWithdraw.id} onClose={() => setToWithdraw(null)} />}
    </div>
  );
}
