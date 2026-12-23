import type { ReactNode } from "react";
import { Link } from "react-router-dom";
import { useAuth } from "@/auth/AuthProvider";
import { Icon, type IconName } from "@/layout/Icon";
import { LoadError, PageHeader, Spinner } from "@/ui";
import { PendingInvites } from "../agency/PendingInvites";
import { NotFound } from "../NotFound";
import { useOverview } from "./queries";

type Tile = { label: string; value: string; to: string; icon?: IconName; waiting?: boolean };

const LIST = "/operator/workspaces";
const FOCUS = "focus:outline-none focus-visible:ring-2 focus-visible:ring-primary/40";

/** One count, and the list it opens. The link reads "{label} - {value}" (spec 9.10, 13). A queue
 * with something in it stands out; the number says the same thing in words. */
function TileLink({ tile, large = false }: { tile: Tile; large?: boolean }) {
  const tone = tile.waiting ? "border-amber-200 bg-amber-50 hover:border-warning" : "border-line bg-white hover:border-primary";
  return (
    <Link to={tile.to} className={`flex h-full items-center gap-3 rounded-card border p-4 ${tone} ${FOCUS}`}>
      {tile.icon && (
        <span aria-hidden className={`flex h-10 w-10 shrink-0 items-center justify-center rounded-xl ${tile.waiting ? "bg-white text-warning" : "bg-primary-soft text-primary-dark"}`}>
          <Icon name={tile.icon} />
        </span>
      )}
      <span className="min-w-0 flex-1">
        <span className="block text-sm text-body">{tile.label}</span>
        <span className="sr-only"> - </span>
        <span className={`block font-bold text-navy ${large ? "text-3xl" : "text-xl"}`}>{tile.value}</span>
      </span>
      <Icon name="chevronRight" className="h-4 w-4 shrink-0 text-body" />
    </Link>
  );
}

function Group({ title, columns, children }: { title: string; columns: string; children: ReactNode }) {
  const id = `overview-${title.toLowerCase().replace(/\s+/g, "-")}`;
  return (
    <section aria-labelledby={id} className="space-y-2">
      <h2 id={id} className="text-sm font-semibold text-navy">{title}</h2>
      <ul className={`grid gap-3 ${columns}`}>{children}</ul>
    </section>
  );
}

/** The operator's landing page (spec D35): counts only, each a link to the list behind it.
 * What waits for an operator comes first. */
export function Overview() {
  const { canOperate } = useAuth();
  const allowed = canOperate("platform.workspaces.view");
  const overview = useOverview(allowed);
  if (!allowed) return <NotFound />;
  const o = overview.data;
  const queues: Tile[] = o
    ? [
        { label: "Waiting to advertise", value: String(o.waiting_to_advertise), to: `${LIST}?tab=waiting`, icon: "clock", waiting: o.waiting_to_advertise > 0 },
        { label: "Listings with open reports", value: String(o.open_report_listings), to: "/operator/reports", icon: "alert", waiting: o.open_report_listings > 0 },
      ]
    : [];
  const workspaces: Tile[] = o
    ? [
        // The number is of active ones, so the list it opens is of active ones.
        { label: "Agencies", value: `${o.agencies.active} active`, to: `${LIST}?kind=agency&status=active` },
        { label: "Private landlords", value: `${o.landlords.active} active`, to: `${LIST}?kind=self_managed&status=active` },
        { label: "New in the last 7 days", value: String(o.new_7_days), to: `${LIST}?created_days=7` },
        { label: "New in the last 30 days", value: String(o.new_30_days), to: `${LIST}?created_days=30` },
        { label: "Suspended", value: String(o.agencies.suspended + o.landlords.suspended), to: `${LIST}?tab=suspended` },
      ]
    : [];
  return (
    <div className="space-y-5">
      <PageHeader title="Overview" />
      {/* An operator with no workspace lands here and never sees Home, so an invite waiting for
          them is shown here as well (spec D64). It draws nothing when none waits. */}
      <PendingInvites />
      {overview.isPending ? (
        <Spinner />
      ) : overview.error ? (
        <LoadError error={overview.error} thing="page" onRetry={() => void overview.refetch()} />
      ) : (
        <>
          <Group title="Waiting for an operator" columns="sm:grid-cols-2">
            {queues.map((tile) => (
              <li key={tile.label}>
                <TileLink tile={tile} large />
              </li>
            ))}
          </Group>
          <Group title="Workspaces" columns="sm:grid-cols-2 lg:grid-cols-3">
            {workspaces.map((tile) => (
              <li key={tile.label}>
                <TileLink tile={tile} />
              </li>
            ))}
          </Group>
          <p className="text-sm text-body">Counts only. Nothing here opens a workspace's records.</p>
        </>
      )}
    </div>
  );
}
