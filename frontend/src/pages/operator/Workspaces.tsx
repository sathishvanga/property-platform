import { useEffect, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { useAuth } from "@/auth/AuthProvider";
import { Icon } from "@/layout/Icon";
import { formatDate } from "@/lib/format";
import { Badge, Button, Card, EmptyState, LoadError, PageHeader, SelectField, Spinner } from "@/ui";
import { NotFound } from "../NotFound";
import { ADVERTISING_LABELS, countsLine, KIND_LABELS, signInLine, STATUS_LABELS } from "./labels";
import { useOperatorWorkspaces, useOverview, type OperatorWorkspaceRow, type WorkspaceFilters } from "./queries";

const LIST = "/operator/workspaces";
const SEARCH_MIN = 2;
const SEARCH_PAUSE_MS = 300;
const TABS = [
  { key: "", label: "All" },
  { key: "waiting", label: "Waiting to advertise" },
  { key: "suspended", label: "Suspended" },
] as const;
type Tab = (typeof TABS)[number]["key"];
const KIND_FILTER = [
  { value: "", label: "All" },
  { value: "agency", label: "Agencies" },
  { value: "self_managed", label: "Private landlords" },
];
const NAME_LINK = "text-sm font-semibold text-navy underline decoration-line underline-offset-4 hover:decoration-primary [overflow-wrap:anywhere]";
const CREATE = "inline-flex h-11 w-full items-center justify-center rounded-xl bg-primary px-4 text-sm font-semibold text-white hover:bg-primary-dark md:w-auto";

const address = (query: Record<string, string>) => {
  const text = new URLSearchParams(Object.entries(query).filter(([, value]) => value)).toString();
  return text ? `${LIST}?${text}` : LIST;
};

/** One workspace: who it is, the three states in words, and counts. Never a record of its own. */
export function WorkspaceBadges({ workspace }: { workspace: Pick<OperatorWorkspaceRow, "kind" | "status" | "advertising_status"> }) {
  const [status, statusTone] = STATUS_LABELS[workspace.status] ?? [workspace.status, "gray"];
  const [advertising, advertisingTone] = ADVERTISING_LABELS[workspace.advertising_status] ?? [workspace.advertising_status, "gray"];
  return (
    <>
      <Badge tone="gray">{KIND_LABELS[workspace.kind] ?? workspace.kind}</Badge>
      <Badge tone={statusTone}>{status}</Badge>
      <Badge tone={advertisingTone}>{advertising}</Badge>
    </>
  );
}

function WorkspaceRow({ workspace: w }: { workspace: OperatorWorkspaceRow }) {
  const landlord = w.kind === "self_managed";
  // A private landlord goes by the owner's name: their workspace's own name tells nobody apart.
  const shownName = (landlord && w.owner_name) || w.name;
  // The name on listings is what is looked at before a workspace may advertise, so it is shown
  // whenever it is not the name already on the row.
  const ownLabel = w.public_label.trim().toLowerCase() !== (landlord ? "private landlord" : shownName.trim().toLowerCase());
  return (
    <li className="flex items-start gap-3 px-1 py-3">
      <span aria-hidden className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-primary-soft text-primary-dark">
        <Icon name={landlord ? "user" : "building"} />
      </span>
      <div className="min-w-0 flex-1">
        <p className="flex flex-wrap items-center gap-x-2 gap-y-1">
          <Link to={`${LIST}/${w.id}`} className={NAME_LINK}>
            {shownName}
          </Link>
          <WorkspaceBadges workspace={w} />
        </p>
        {landlord && w.owner_name && <p className="mt-0.5 text-sm text-body">Private landlord</p>}
        {ownLabel && <p className="mt-0.5 text-sm text-body [overflow-wrap:anywhere]">{`Name shown on listings: ${w.public_label}`}</p>}
        {/* One line with a dot between on a wide screen; a line each on a small one. */}
        <p className="mt-0.5 flex flex-col gap-x-1.5 text-xs text-body md:flex-row md:flex-wrap">
          <span>{`Created ${formatDate(w.created_at)}`}</span>
          <span aria-hidden className="hidden md:inline">·</span>
          <span>{signInLine(w.last_team_sign_in, formatDate)}</span>
        </p>
        <p className="mt-0.5 text-xs text-body">{countsLine(w)}</p>
      </div>
    </li>
  );
}

/** Every workspace on the platform (spec 9.10): the review queue, the suspended ones and a search. */
export function Workspaces() {
  const { canOperate } = useAuth();
  const allowed = canOperate("platform.workspaces.view");
  const [params, setParams] = useSearchParams();
  const tab: Tab = TABS.find((t) => t.key === params.get("tab"))?.key ?? "";
  const kind = KIND_FILTER.find((k) => k.value && k.value === params.get("kind"))?.value as WorkspaceFilters["kind"];
  const days = [7, 30].find((n) => String(n) === params.get("created_days"));
  const page = Math.max(1, Math.floor(Number(params.get("page"))) || 1);
  const [typed, setTyped] = useState("");
  const [q, setQ] = useState("");
  const filters: WorkspaceFilters = {
    ...(tab === "waiting" ? { advertising: "waiting" as const } : {}),
    ...(tab === "suspended" ? { status: "suspended" as const } : {}),
    ...(kind ? { kind } : {}),
    ...(days ? { created_days: days } : {}),
    ...(q ? { q } : {}),
    page,
  };
  const list = useOperatorWorkspaces(filters, allowed);
  const overview = useOverview(allowed);

  const set = (changes: Record<string, string>) => {
    const next = new URLSearchParams(params);
    for (const [key, value] of Object.entries(changes)) {
      if (value) next.set(key, value);
      else next.delete(key);
    }
    setParams(next, { replace: true });
  };
  const wanted = typed.trim().length >= SEARCH_MIN ? typed.trim() : "";
  useEffect(() => {
    if (wanted === q) return;
    // Wait for a pause in the typing; one letter is not a search. A new search starts at page 1.
    const timer = window.setTimeout(() => {
      setQ(wanted);
      setParams(
        (prev) => {
          const next = new URLSearchParams(prev);
          next.delete("page");
          return next;
        },
        { replace: true },
      );
    }, SEARCH_PAUSE_MS);
    return () => window.clearTimeout(timer);
  }, [wanted, q, setParams]);

  if (!allowed) return <NotFound />;

  const waiting = overview.data?.waiting_to_advertise;
  const data = list.data;
  const narrowed = Boolean(q || kind || days);
  return (
    <div className="space-y-4">
      <PageHeader
        title="Agencies and landlords"
        actions={canOperate("platform.workspaces.manage") && <Link to={`${LIST}/new`} className={CREATE}>Create an agency</Link>}
      />
      <nav aria-label="Workspaces" className="flex flex-wrap gap-x-2 border-b border-line">
        {TABS.map((t) => {
          const open = t.key === tab;
          return (
            <Link
              key={t.key}
              to={address({ tab: t.key, kind: kind ?? "" })}
              aria-current={open ? "page" : undefined}
              className={`-mb-px inline-flex h-11 items-center border-b-2 px-3 text-sm font-semibold focus:outline-none focus-visible:ring-2 focus-visible:ring-primary/40 ${open ? "border-primary text-primary-dark" : "border-transparent text-body hover:border-line hover:text-navy"}`}
            >
              {t.key === "waiting" && waiting !== undefined ? `${t.label} (${waiting})` : t.label}
            </Link>
          );
        })}
      </nav>
      <div className="grid gap-3 md:grid-cols-[1fr_200px] md:items-end">
        <div>
          <label htmlFor="workspace-search" className="block text-sm font-semibold text-navy">Search by name, or an admin's exact email</label>
          <div className="relative mt-1">
            <Icon name="search" className="pointer-events-none absolute left-3 top-3 h-5 w-5 text-body" />
            <input
              id="workspace-search"
              type="search"
              value={typed}
              onChange={(e) => setTyped(e.target.value)}
              maxLength={320}
              autoComplete="off"
              className="h-11 w-full rounded-xl border border-line bg-white pl-10 pr-3 text-sm text-navy focus:outline-none focus:ring-2 focus:ring-primary/40"
            />
          </div>
        </div>
        <SelectField label="Kind" name="kind" value={kind ?? ""} onChange={(v) => set({ kind: v, page: "" })} options={KIND_FILTER} />
      </div>
      {days && (
        <p className="text-sm text-body">
          {`Created in the last ${days} days.`}{" "}
          <Link to={address({ tab, kind: kind ?? "" })} className="font-semibold text-primary underline">
            Show all
          </Link>
        </p>
      )}
      {list.isPending ? (
        <Spinner />
      ) : list.error ? (
        <LoadError error={list.error} thing="list" onRetry={() => void list.refetch()} />
      ) : !data || data.items.length === 0 ? (
        <EmptyState
          title="No workspaces match"
          text={narrowed ? "Try another search, or change the filters." : tab === "waiting" ? "Nothing is waiting to advertise." : tab === "suspended" ? "No workspace is suspended." : undefined}
        />
      ) : (
        <>
          <p role="status" className="text-xs text-body">
            {`${data.total === 1 ? "1 workspace" : `${data.total} workspaces`}, ${tab === "waiting" ? "oldest first" : "newest first"}`}
          </p>
          <Card className="p-2 md:p-3">
            <ul aria-busy={list.isPlaceholderData || undefined} className={`divide-y divide-surface ${list.isPlaceholderData ? "opacity-60" : ""}`}>
              {data.items.map((w) => (
                <WorkspaceRow key={w.id} workspace={w} />
              ))}
            </ul>
          </Card>
          {data.total_pages > 1 && (
            <nav aria-label="Pages" className="flex items-center justify-between gap-3">
              <Button variant="secondary" disabled={data.page <= 1} onClick={() => set({ page: data.page > 2 ? String(data.page - 1) : "" })}>
                Previous
              </Button>
              <span className="text-sm text-body">{`Page ${data.page} of ${data.total_pages}`}</span>
              <Button variant="secondary" disabled={data.page >= data.total_pages} onClick={() => set({ page: String(data.page + 1) })}>
                Next
              </Button>
            </nav>
          )}
        </>
      )}
    </div>
  );
}
