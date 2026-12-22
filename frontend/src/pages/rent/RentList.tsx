import { Link, useSearchParams } from "react-router-dom";
import { errorText } from "@/api/errors";
import { useAuth } from "@/auth/AuthProvider";
import { formatDate, formatMoney, formatRent } from "@/lib/format";
import { Badge, Button, Card, EmptyState, LinkRow, LoadError, PageHeader, Spinner } from "@/ui";
import { Forbidden } from "../Forbidden";
import { HomeRentCard } from "./RentCards";
import { ReminderSettingsCard } from "./ReminderSettings";
import { useRentList, type RentFilter, type RentRow } from "./queries";

const TABS: { key: RentFilter; label: string; empty: string }[] = [
  { key: "all", label: "All", empty: "No active or tracked tenancies yet." },
  { key: "arrears", label: "In arrears", empty: "No tenancy is in arrears." },
  { key: "untracked", label: "Not tracked", empty: "Every active tenancy is tracked." },
];

function lines(r: RentRow): string[] {
  const who = [r.lead_tenant_name, formatRent(r.rent_pence, r.rent_frequency)].filter(Boolean).join(" · ");
  if (!r.tracked) return [who, "Rent not tracked"];
  const balance = r.balance_pence ?? 0;
  const owed = balance < 0 ? `${formatMoney(-balance)} paid ahead` : `Balance ${formatMoney(balance)}`;
  // Separate lines: rows truncate, and these figures must stay readable on a narrow screen.
  const due = r.next_due_on ? `Next due ${formatMoney(r.next_due_pence ?? 0)} on ${formatDate(r.next_due_on)}` : null;
  return [who, owed, due, r.tenancy_status === "ended" ? "Ended" : null].filter((line): line is string => Boolean(line));
}

/** Ordered by tenancy (newest first), never by recent activity; the server works out each
 * row's next due date and arrears, and "Load more" reaches every row. */
export function RentList() {
  const { can } = useAuth();
  // Checked before the list mounts, so a user without the permission never requests it.
  return can("rent.manage") ? <RentListPage /> : <Forbidden />;
}

function RentListPage() {
  const { can } = useAuth();
  const [params, setParams] = useSearchParams();
  const filter = (TABS.find((t) => t.key === params.get("filter"))?.key ?? "all") as RentFilter;
  const propertyId = params.get("property_id");
  const list = useRentList(filter, propertyId);
  const tab = TABS.find((t) => t.key === filter) ?? TABS[0];
  const choose = (key: RentFilter) => {
    const next = new URLSearchParams(params);
    if (key === "all") next.delete("filter");
    else next.set("filter", key);
    setParams(next, { replace: true });
  };
  return (
    <div className="space-y-4">
      <PageHeader title="Rent" subtitle="Rent due and received, as recorded. The app never takes or holds money." />
      {can("rent.statements") && (
        <Link className="text-sm font-semibold text-primary" to="/finance">
          Landlord statements and exports
        </Link>
      )}
      {!propertyId && <HomeRentCard />}
      {!propertyId && <ReminderSettingsCard />}
      <nav aria-label="Rent lists" className="flex flex-wrap gap-2">
        {TABS.map((t) => (
          <button
            key={t.key}
            type="button"
            aria-pressed={t.key === filter}
            onClick={() => choose(t.key)}
            className={`min-h-11 rounded-xl px-4 text-sm font-semibold ${t.key === filter ? "bg-primary text-white" : "bg-white text-navy ring-1 ring-line"}`}
          >
            {t.label}
          </button>
        ))}
      </nav>
      {propertyId && (
        <p className="text-sm text-body">
          Showing one property.{" "}
          <Link className="font-semibold text-primary" to={filter === "all" ? "/rent" : `/rent?filter=${filter}`}>
            Show all properties
          </Link>
        </p>
      )}
      {list.isLoading ? (
        <Spinner />
      ) : list.error && list.items.length === 0 ? (
        <LoadError error={list.error} thing="rent list" onRetry={list.refetch} />
      ) : list.items.length === 0 ? (
        <EmptyState title={tab.empty} />
      ) : (
        <Card>
          <ul className="divide-y divide-surface">
            {list.items.map((r) => (
              <li key={r.id}>
                <LinkRow
                  to={`/tenancies/${r.id}/rent`}
                  icon="wallet"
                  title={r.address}
                  lines={lines(r)}
                  badge={(r.arrears_pence ?? 0) > 0 ? <Badge tone="red">{formatMoney(r.arrears_pence ?? 0)} in arrears</Badge> : undefined}
                />
              </li>
            ))}
          </ul>
          {!!list.error && (
            <div className="mt-3 flex flex-wrap items-center justify-between gap-2">
              <p role="alert" className="text-sm font-medium text-red-700">
                {errorText(list.error, "Couldn't load the latest rent list.")}
              </p>
              {!list.hasMore && (
                <Button variant="secondary" onClick={list.refetch}>
                  Retry
                </Button>
              )}
            </div>
          )}
          {list.hasMore && (
            <Button variant="secondary" className="mt-3 w-full" loading={list.isLoadingMore} onClick={list.loadMore}>
              Load more
            </Button>
          )}
        </Card>
      )}
    </div>
  );
}
