import { useMemo } from "react";
import { Link } from "react-router-dom";
import { errorText } from "@/api/errors";
import { useAuth } from "@/auth/AuthProvider";
import { roleGroup } from "@/layout/nav";
import { formatDate } from "@/lib/format";
import { Button, Spinner, TAP_TARGET } from "@/ui";
import { useMyTenancies } from "../tenancies/queries";
import { activityLink } from "./links";
import { useActivity, type ActivityScope } from "./queries";

/** A list of activity lines: date, sentence, property and a link to the record. */
export function ActivityList({
  scope,
  showProperty = true,
  empty = "No activity yet.",
  paged = true,
}: {
  scope: ActivityScope;
  showProperty?: boolean;
  empty?: string;
  paged?: boolean;
}) {
  const { role } = useAuth();
  const group = roleGroup(role);
  const list = useActivity(scope);
  // A tenant's tenancy and rent lines link only to a tenancy their own pages list (spec D17).
  const mine = useMyTenancies(group === "tenant");
  const myTenancies = useMemo(() => new Set((mine.data ?? []).map((t) => t.id)), [mine.data]);
  if (list.isLoading) return <Spinner />;
  if (list.error && list.items.length === 0) {
    return (
      <div className="flex flex-wrap items-center justify-between gap-2">
        <p role="alert" className="text-sm font-medium text-red-700">
          {errorText(list.error, "Couldn't load activity.")}
        </p>
        <Button variant="secondary" onClick={list.refetch}>
          Retry
        </Button>
      </div>
    );
  }
  if (list.items.length === 0) return <p className="text-sm text-body">{empty}</p>;
  return (
    <>
      <ul className="divide-y divide-surface" aria-label="Activity">
        {list.items.map((item) => {
          const to = activityLink(item, group, myTenancies);
          return (
            <li key={item.id} className="flex flex-wrap items-start justify-between gap-2 py-3">
              <div className="min-w-0 flex-1">
                <p className="text-sm font-semibold text-navy">{item.text}</p>
                <p className="text-xs text-body">{`${formatDate(item.occurred_at)}${showProperty ? ` · ${item.property_label}` : ""}`}</p>
              </div>
              {to && (
                <Link to={to} className={`${TAP_TARGET} text-sm font-semibold text-primary`} aria-label={`Open: ${item.text}`}>
                  Open
                </Link>
              )}
            </li>
          );
        })}
      </ul>
      {paged && list.hasMore && (
        <Button variant="secondary" className="mt-3 w-full" loading={list.isLoadingMore} onClick={list.loadMore}>
          Load more
        </Button>
      )}
    </>
  );
}
