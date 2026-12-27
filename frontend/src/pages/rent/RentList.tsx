import { Link, useSearchParams } from "react-router-dom";
import { useAuth } from "@/auth/AuthProvider";
import { formatDate, formatMoney, formatRent } from "@/lib/format";
import { Badge, EmptyState, PageHeader, RecordList, TabButtons, TAP_TARGET } from "@/ui";
import { Forbidden } from "../Forbidden";
import { HomeRentCard } from "./RentCards";
import { ReminderSettingsCard } from "./ReminderSettings";
import { useRentList, type RentFilter, type RentRow } from "./queries";

const TABS: { key: RentFilter; label: string; empty: string }[] = [
  { key: "all", label: "All", empty: "No active or tracked tenancies yet." },
  { key: "arrears", label: "In arrears", empty: "No tenancy is in arrears." },
  { key: "untracked", label: "Not tracked", empty: "Every active tenancy is tracked." },
];

function lines(r: RentRow): (string | null)[] {
  const who = [r.lead_tenant_name, formatRent(r.rent_pence, r.rent_frequency)].filter(Boolean).join(" · ");
  if (!r.tracked) return [who, "Rent not tracked", null];
  const balance = r.balance_pence ?? 0;
  const owed = balance < 0 ? `${formatMoney(-balance)} paid ahead` : `Balance ${formatMoney(balance)}`;
  const due = r.next_due_on ? `Next due ${formatMoney(r.next_due_pence ?? 0)} on ${formatDate(r.next_due_on)}` : null;
  return [who, owed, [due, r.tenancy_status === "ended" ? "Ended" : null].filter(Boolean).join(" · ") || null];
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
      <PageHeader title="Rent" subtitle="Rent due and received, as recorded. The app never takes or holds money.">
        <TabButtons label="Rent lists" tabs={TABS} current={filter} onChange={(key) => choose(key as RentFilter)} />
      </PageHeader>
      {can("rent.statements") && (
        <Link className={`${TAP_TARGET} text-sm font-semibold text-primary`} to="/finance">
          Landlord statements and exports
        </Link>
      )}
      {!propertyId && <HomeRentCard />}
      {propertyId && (
        <p className="text-sm text-body">
          Showing one property.{" "}
          <Link className={`${TAP_TARGET} font-semibold text-primary`} to={filter === "all" ? "/rent" : `/rent?filter=${filter}`}>
            Show all properties
          </Link>
        </p>
      )}
      <RecordList
        list={list}
        things="the rent list"
        head={["Home", "Tenant and rent", "Balance", "Next due", "Status"]}
        row={(r) => ({
          to: `/tenancies/${r.id}/rent`,
          title: r.address,
          cells: lines(r),
          badge: (r.arrears_pence ?? 0) > 0 ? <Badge tone="red">{formatMoney(r.arrears_pence ?? 0)} in arrears</Badge> : undefined,
        })}
        empty={<EmptyState title={tab.empty} />}
      />
      {!propertyId && <ReminderSettingsCard />}
    </div>
  );
}
