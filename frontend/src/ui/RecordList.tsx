import type { ReactNode } from "react";
import { Link } from "react-router-dom";
import { errorText } from "@/api/errors";
import { Icon } from "@/layout/Icon";
import { Button } from "./Button";
import { EmptyState } from "./EmptyState";
import { Spinner } from "./Spinner";

type List<T> = {
  items: T[];
  isLoading: boolean;
  error: unknown;
  hasMore: boolean;
  loadMore: () => void;
  isLoadingMore: boolean;
  refetch: () => void;
};

export type Row = { to: string; title: string; cells: (string | null)[]; badge?: ReactNode };

const COLUMNS: Record<number, string> = {
  1: "md:grid-cols-[minmax(0,1.5fr)_minmax(0,1.5fr)_10rem]",
  2: "md:grid-cols-[minmax(0,1.4fr)_minmax(0,1.4fr)_minmax(0,1fr)_10rem]",
  3: "md:grid-cols-[minmax(0,1.5fr)_minmax(0,1.1fr)_minmax(0,1.2fr)_minmax(0,1fr)_9rem]",
};

/** Every list of records in the app: the same loading, failed, empty and "Load more" states. On a
 * wide screen each record is one line under headings that stay in view; on a phone it is a card
 * with nothing cut off. `head` names the first column, one per cell, and the status. */
export function RecordList<T extends { id: string }>({
  list, things, head, row, empty,
}: { list: List<T>; things: string; head: string[]; row: (item: T) => Row; empty: ReactNode }) {
  if (list.isLoading) return <Spinner />;
  if (list.error != null && list.items.length === 0) {
    return (
      <EmptyState
        title={`Couldn't load ${things}`}
        text={errorText(list.error, "Please try again.")}
        action={<Button onClick={list.refetch}>Retry</Button>}
      />
    );
  }
  if (list.items.length === 0) return <>{empty}</>;
  const columns = COLUMNS[head.length - 2] ?? COLUMNS[2];
  return (
    <div className="rounded-card border border-line bg-white">
      <div
        aria-hidden
        className={`list-head sticky top-[var(--header-height)] z-10 hidden gap-4 rounded-t-card border-b border-line bg-[#F7F9FC] py-2 pl-4 pr-11 text-[13px] font-semibold text-body md:grid ${columns}`}
      >
        {head.map((h) => <span key={h}>{h}</span>)}
      </div>
      <ul className="divide-y divide-surface">
        {list.items.map((item) => {
          const r = row(item);
          return (
            <li key={item.id}>
              <Link to={r.to} className="flex items-center gap-3 px-4 py-3 hover:bg-primary-soft focus:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-primary/60">
                <span className={`grid min-w-0 flex-1 gap-x-4 gap-y-0.5 md:items-center ${columns}`}>
                  <span className="text-sm font-semibold text-navy [overflow-wrap:anywhere]">{r.title}</span>
                  {r.cells.map((cell, i) => (
                    <span key={i} className={`text-sm text-body [overflow-wrap:anywhere] ${cell ? "" : "hidden md:block"}`}>{cell}</span>
                  ))}
                  <span className={r.badge ? "mt-1 block md:mt-0" : "hidden md:block"}>{r.badge}</span>
                </span>
                <Icon name="chevronRight" className="h-4 w-4 shrink-0 text-body" />
              </Link>
            </li>
          );
        })}
      </ul>
      {(list.error != null || list.hasMore) && (
        <div className="space-y-3 border-t border-surface p-3">
          {list.error != null && (
            <p role="alert" className="text-sm font-semibold text-red-700">
              {`Couldn't load more ${things}. ${errorText(list.error, "Please try again.")}`}
            </p>
          )}
          <Button variant="secondary" className="w-full" loading={list.isLoadingMore} onClick={list.hasMore ? list.loadMore : list.refetch}>
            {list.error != null ? "Try again" : "Load more"}
          </Button>
        </div>
      )}
    </div>
  );
}
