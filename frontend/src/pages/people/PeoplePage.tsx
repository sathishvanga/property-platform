import { useEffect, useRef, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { useAuth } from "@/auth/AuthProvider";
import { useSelfManaged } from "@/auth/workspace";
import { Icon } from "@/layout/Icon";
import { useFocusFallback } from "@/lib/useFocusFallback";
import { useLastPage } from "@/lib/useLastPage";
import { Button, Card, EmptyState, LoadError, PageHeader, SelectField, Spinner, TAP_TARGET } from "@/ui";
import { Forbidden } from "../Forbidden";
import { InviteDialog } from "./InviteDialog";
import { GROUPS, STATE_FILTER, STATE_LABELS, TENANT_INVITE_NOTE, type InviteRole, type PeopleGroup, type PeopleState } from "./labels";
import { ResendAllDialog, useRowActions } from "./PeopleDialogs";
import { PeopleRow, rowActions } from "./PeopleRow";
import { usePeople } from "./queries";

const SEARCH_MIN = 2;
const SEARCH_PAUSE_MS = 300;

/** Spec 9.4: what an empty tab says. An owner adds joint landlords from a property, so their
 * Landlords tab says where people come from, not "add". */
function emptyWords(group: PeopleGroup, selfManaged: boolean): { title: string; text: string } {
  if (group === "team") return { title: "Only you so far", text: "Invite the people who work with you." };
  if (group === "tenants") return { title: "No tenants yet", text: "Tenants appear here when you create their tenancy." };
  return selfManaged
    ? { title: "No landlords yet", text: "Joint landlords appear here when you add them to a property." }
    : { title: "No landlords yet", text: "Add the landlords whose properties you manage." };
}

const isState = (value: string | null): value is PeopleState => value !== null && value in STATE_LABELS;

export function PeoplePage() {
  const { can, activeMembership } = useAuth();
  const selfManaged = useSelfManaged();
  const [params, setParams] = useSearchParams();
  // A self-managed workspace has no team, so no Team tab (spec 6.2).
  const groups = GROUPS.filter((g) => g.key !== "team" || (can("staff.view") && !selfManaged));
  const group = groups.find((g) => g.key === params.get("tab"))?.key ?? groups[0].key;
  const asked = params.get("state");
  const state = isState(asked) ? asked : "";
  const page = Math.max(1, Math.floor(Number(params.get("page"))) || 1);
  const [typed, setTyped] = useState("");
  const [q, setQ] = useState("");
  const allowed = can("people.view");
  const people = usePeople(group, q, state, page, allowed);
  const [inviting, setInviting] = useState(false);
  const [resendingAll, setResendingAll] = useState(false);
  const workspace = activeMembership?.agency_name ?? "this workspace";
  const rows = useRowActions(workspace);
  // After "Remove access", "Cancel invite" or "Remove" the row has left the list and so has the
  // button that opened the question: focus goes to the list, not nowhere.
  const results = useRef<HTMLDivElement>(null);
  useFocusFallback(rows.dialog !== null, results);

  const set = (changes: Record<string, string>) => {
    const next = new URLSearchParams(params);
    for (const [key, value] of Object.entries(changes)) {
      if (value) next.set(key, value);
      else next.delete(key);
    }
    setParams(next, { replace: true });
  };
  const pastTheEnd = useLastPage(people.data, !people.isPlaceholderData, (last) => set({ page: last > 1 ? String(last) : "" }));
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

  if (!allowed) return <Forbidden />;

  const inviteRoles: InviteRole[] = selfManaged
    ? []
    : [...(can("staff.invite") ? (["agency_admin", "agency_staff"] as const) : []), ...(can("people.manage") ? (["landlord"] as const) : [])];
  // Team: admins. Landlords: everyone who manages people. Tenants: never, they come with a tenancy.
  const canInviteHere = group === "team" ? inviteRoles.includes("agency_staff") : group === "landlords" && inviteRoles.includes("landlord");
  const canResendAll = group === "team" ? can("staff.invite") : can("people.manage");
  const data = people.data;
  const pending = data?.pending ?? 0;
  const filtered = Boolean(q || state);
  // The team always has at least the person looking at it.
  const onlyYou = group === "team" && !filtered && data?.total === 1 && data.items[0]?.is_you === true;
  const empty = emptyWords(group, selfManaged);
  const invite = (
    <Button className="w-full md:w-auto" onClick={() => setInviting(true)}>
      Invite
    </Button>
  );

  return (
    <div className="space-y-4">
      <PageHeader
        title="People"
        subtitle={`Everyone with access to ${workspace}`}
        actions={
          (canInviteHere || (canResendAll && pending > 0)) && (
            <>
              {canResendAll && pending > 0 && (
                <Button variant="secondary" className="w-full md:w-auto" onClick={() => setResendingAll(true)}>
                  {`Resend all pending (${pending})`}
                </Button>
              )}
              {canInviteHere && invite}
            </>
          )
        }
      />
      <nav aria-label="People lists" className="flex flex-wrap gap-x-2 border-b border-line">
        {groups.map((g) => {
          const open = g.key === group;
          return (
            <Link
              key={g.key}
              to={`/people?tab=${g.key}`}
              aria-current={open ? "page" : undefined}
              className={`-mb-px inline-flex h-11 items-center border-b-2 px-3 text-sm font-semibold focus:outline-none focus-visible:ring-2 focus-visible:ring-primary/40 ${open ? "border-primary text-primary-dark" : "border-transparent text-body hover:border-line hover:text-navy"}`}
            >
              {g.label}
            </Link>
          );
        })}
      </nav>
      {group === "tenants" && (
        <p className="text-sm text-body">
          {TENANT_INVITE_NOTE}{" "}
          <Link to="/tenancies" className={`${TAP_TARGET} font-semibold text-primary underline`}>
            Go to tenancies
          </Link>
        </p>
      )}
      {group === "landlords" && selfManaged && <p className="text-sm text-body">Add a joint landlord from the property's page.</p>}
      <div className="grid gap-3 md:grid-cols-[1fr_200px] md:items-end">
        <div>
          <label htmlFor="people-search" className="sr-only">Search by name or email</label>
          <div className="relative">
            <Icon name="search" className="pointer-events-none absolute left-3 top-3 h-5 w-5 text-body" />
            <input
              id="people-search"
              type="search"
              value={typed}
              onChange={(e) => setTyped(e.target.value)}
              maxLength={100}
              placeholder="Search by name or email"
              className="h-11 w-full rounded-xl border border-line bg-white pl-10 pr-3 text-sm text-navy focus:outline-none focus:ring-2 focus:ring-primary/40"
            />
          </div>
        </div>
        <SelectField label="State" name="state" value={state} onChange={(v) => set({ state: v, page: "" })} options={STATE_FILTER} />
      </div>
      <div ref={results} tabIndex={-1} role="group" aria-label={`${groups.find((g) => g.key === group)?.label ?? "People"} list`} className="space-y-4 outline-none">
      {people.isPending || pastTheEnd ? (
        <Spinner />
      ) : people.error ? (
        <LoadError error={people.error} thing="list" onRetry={() => void people.refetch()} />
      ) : !data || data.items.length === 0 ? (
        filtered ? (
          <EmptyState title="Nobody matches that search" text="Try another name or email, or change the State filter." />
        ) : (
          <EmptyState title={empty.title} text={empty.text} action={canInviteHere ? invite : undefined} />
        )
      ) : (
        <>
          <p role="status" className="text-xs text-body">
            {data.total === 1 ? "1 person" : `${data.total} people`}
          </p>
          <Card className="p-2 md:p-3">
            <ul aria-busy={people.isPlaceholderData || undefined} className={`divide-y divide-surface ${people.isPlaceholderData ? "opacity-60" : ""}`}>
              {data.items.map((row) => (
                <PeopleRow
                  key={row.membership_id}
                  row={row}
                  group={group}
                  actions={rowActions(row, can, selfManaged)}
                  onAction={(action) => rows.start(action, row)}
                  sending={rows.sending?.target.membership_id === row.membership_id ? rows.sending.action : null}
                  busy={rows.busy}
                  refused={rows.refused?.membership_id === row.membership_id ? rows.refused.text : null}
                />
              ))}
            </ul>
          </Card>
          {onlyYou && <EmptyState title={empty.title} text={empty.text} action={canInviteHere ? invite : undefined} />}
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
      {inviting && <InviteDialog roles={inviteRoles} initial={group === "landlords" ? "landlord" : "agency_staff"} onClose={() => setInviting(false)} />}
      {resendingAll && <ResendAllDialog group={group} count={pending} onClose={() => setResendingAll(false)} />}
      {rows.dialog}
    </div>
  );
}
