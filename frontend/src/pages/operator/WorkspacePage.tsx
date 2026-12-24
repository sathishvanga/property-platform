import { useId, useRef, useState, type ReactNode } from "react";
import { Link, useParams } from "react-router-dom";
import { ApiError } from "@/api/errors";
import { useAuth } from "@/auth/AuthProvider";
import { Icon } from "@/layout/Icon";
import { initials, ROLE_LABELS } from "@/layout/nav";
import { formatDate } from "@/lib/format";
import { useFocusFallback } from "@/lib/useFocusFallback";
import { Badge, Button, KeyValue, LoadError, PageHeader, Spinner } from "@/ui";
import { CMP_SCHEME_OPTIONS, isDefaultLabel, optionLabel, REDRESS_OPTIONS } from "../agency/agencyForm";
import { NotFound } from "../NotFound";
import { STATE_LABELS, STATE_TONES } from "../people/labels";
import { ADVERTISING_LABELS, countParts, HISTORY_ACTION_LABELS, signInLine, STATUS_LABELS } from "./labels";
import { PublicBadge } from "./PublicBadge";
import { useOperatorWorkspace, type OperatorWorkspace } from "./queries";
import { SameNameWarning } from "./SameNameWarning";
import { WorkspaceDialog, type DialogKind } from "./WorkspaceDialogs";
import { WorkspaceBadges } from "./Workspaces";

const NOT_RECORDED = "Not recorded";
const or = (value: string | null | undefined) => value?.trim() || NOT_RECORDED;
/** Read by a screen reader and found in the row's text, not drawn: the columns say it to the eye. */
const Dash = () => <span className="sr-only"> - </span>;

/** A card with its name as a heading, so each is a named region; `action` sits beside the name. */
function Panel({ title, action, className = "", children }: { title: string; action?: ReactNode; className?: string; children: ReactNode }) {
  const headingId = useId();
  return (
    <section aria-labelledby={headingId} className={`min-w-0 rounded-card border border-line bg-white p-4 [overflow-wrap:anywhere] ${className}`}>
      <div className="mb-2 flex flex-wrap items-center justify-between gap-2">
        <h2 id={headingId} className="text-base font-semibold text-navy">{title}</h2>
        {action}
      </div>
      {children}
    </section>
  );
}

/** One of the two states an operator decides, with the buttons that change it. */
function Decision({ name, badge, note, hint, children }: { name: string; badge: ReactNode; note?: string; hint?: string; children?: ReactNode }) {
  return (
    <div className="flex flex-col gap-3 py-3 first:pt-0 last:pb-0 md:flex-row md:items-center md:justify-between">
      <div className="min-w-0 [overflow-wrap:anywhere]">
        <p className="flex flex-wrap items-center gap-2">
          <span className="text-sm font-semibold text-navy">{name}</span>
          {badge}
        </p>
        {note && <p className="mt-1 text-sm text-body">{`Reason its admins read: ${note}`}</p>}
        {hint && <p className="mt-1 text-sm text-body">{hint}</p>}
      </div>
      {children && <div className="flex shrink-0 flex-wrap gap-2">{children}</div>}
    </div>
  );
}

function redress(w: OperatorWorkspace): string {
  if (!w.redress_scheme) return NOT_RECORDED;
  const scheme = optionLabel(REDRESS_OPTIONS, w.redress_scheme);
  return w.redress_number ? `${scheme}, membership number ${w.redress_number}` : scheme;
}

function clientMoney(w: OperatorWorkspace): string {
  if (w.cmp_state === "no_client_money") return "States that it does not hold client money";
  if (w.cmp_state !== "member") return NOT_RECORDED;
  const scheme = optionLabel(CMP_SCHEME_OPTIONS.slice(1), w.cmp_scheme);
  return w.cmp_number ? `${scheme}, membership number ${w.cmp_number}` : scheme;
}

/** One workspace as an operator sees it (spec 9.10): what it says about itself, who runs it,
 * counts, its public listings and what operators did. Never a record of its own. */
export function WorkspacePage() {
  const { canOperate } = useAuth();
  const allowed = canOperate("platform.workspaces.view");
  const { workspaceId = "" } = useParams();
  const query = useOperatorWorkspace(workspaceId, allowed);
  const [dialog, setDialog] = useState<DialogKind | null>(null);
  const decisions = useRef<HTMLElement>(null);
  // The button that opened a dialog is often gone once the action is done ("Suspend" is now
  // "Reinstate"), so focus would be lost: it goes to the decisions instead.
  useFocusFallback(dialog !== null, decisions);

  if (!allowed) return <NotFound />;
  if (query.isPending) return <Spinner />;
  // The address holds the only thing this request sends, so a 422 is a mistyped or cut address:
  // there is no such workspace, and trying again could never help.
  const malformed = query.error instanceof ApiError && query.error.problem.status === 422;
  if (query.error) return <LoadError error={query.error} thing="workspace" notFound={malformed} onRetry={() => void query.refetch()} />;
  const w = query.data;
  const agency = w.kind === "agency";
  const manage = canOperate("platform.workspaces.manage");
  const [status, statusTone] = STATUS_LABELS[w.status] ?? [w.status, "gray"];
  const [advertising, advertisingTone] = ADVERTISING_LABELS[w.advertising_status] ?? [w.advertising_status, "gray"];
  const seeListings = canOperate("marketplace.listings.view");
  // A private landlord on the default name was never reviewed, so there is no approval to
  // withdraw: the API refuses it (spec D46). The button is not offered and a line says what to do.
  const noReview = !agency && isDefaultLabel(w.public_label);
  const fees = /^https:\/\//i.test(w.fees_url ?? "") ? w.fees_url : null;

  return (
    <div className="space-y-4">
      <div className="space-y-2">
        <PageHeader title={w.name} subtitle={`Created ${formatDate(w.created_at)}`} back="/operator/workspaces" />
        <p className="flex flex-wrap gap-2">
          <WorkspaceBadges workspace={w} />
        </p>
      </div>

      <section ref={decisions} tabIndex={-1} aria-label="Decisions" className="divide-y divide-surface rounded-card border border-line bg-white p-4 outline-none">
        <Decision
          name="Advertising"
          badge={<Badge tone={advertisingTone}>{advertising}</Badge>}
          note={w.advertising_status === "refused" ? w.advertising_note : undefined}
          hint={manage && noReview && w.advertising_status === "approved" ? "This name needs no review. Suspend the workspace if it must stop advertising." : undefined}
        >
          {manage && w.advertising_status !== "approved" && <Button onClick={() => setDialog("approve")}>Approve advertising</Button>}
          {manage && w.advertising_status === "waiting" && (
            <Button variant="destructive" onClick={() => setDialog("refuse")}>
              Refuse
            </Button>
          )}
          {manage && w.advertising_status === "approved" && !noReview && (
            <Button variant="destructive" onClick={() => setDialog("withdraw")}>
              Withdraw approval
            </Button>
          )}
        </Decision>
        <Decision name="Workspace" badge={<Badge tone={statusTone}>{status}</Badge>} note={w.status === "suspended" ? w.suspension_note : undefined}>
          {manage && w.status === "active" && (
            <Button variant="destructive" onClick={() => setDialog("suspend")}>
              Suspend
            </Button>
          )}
          {manage && w.status === "suspended" && <Button onClick={() => setDialog("reinstate")}>Reinstate</Button>}
        </Decision>
      </section>

      <div className="grid gap-4 lg:grid-cols-2">
        <Panel title="Details">
          <KeyValue
            rows={
              agency
                ? [
                    { label: "Agency name", value: w.name },
                    { label: "Name shown on listings", value: w.public_label },
                    { label: "Contact email", value: or(w.contact_email) },
                    { label: "Contact phone", value: or(w.contact_phone) },
                    { label: "Office address", value: or(w.office_address) },
                    { label: "Office postcode", value: or(w.office_postcode) },
                  ]
                : [
                    { label: "Workspace name", value: w.name },
                    { label: "Name shown on listings", value: w.public_label },
                  ]
            }
          />
          {agency && <p className="border-t border-surface pt-2.5 text-sm text-body">{w.terms_accepted_at ? `Terms accepted ${formatDate(w.terms_accepted_at)}` : "Terms: Not recorded"}</p>}
          <SameNameWarning count={w.same_name_workspaces} className="mt-3" />
        </Panel>

        {agency && (
          <Panel title="As stated by the agent">
            <KeyValue
              rows={[
                { label: "Redress scheme", value: redress(w) },
                { label: "Client money protection", value: clientMoney(w) },
                {
                  label: "Fees",
                  value: fees ? (
                    <a href={fees} target="_blank" rel="noopener noreferrer" className="font-semibold text-primary underline">
                      {fees}
                    </a>
                  ) : (
                    or(w.fees_url)
                  ),
                },
              ]}
            />
            <p className="border-t border-surface pt-2.5 text-sm text-body">The platform has not checked these.</p>
          </Panel>
        )}

        <Panel
          title="People who run it"
          action={
            agency &&
            manage && (
              <Button variant="secondary" onClick={() => setDialog("admin")}>
                Invite an admin
              </Button>
            )
          }
        >
          {w.people.length === 0 ? (
            <p className="text-sm text-body">{agency ? "No admins" : "No owner"}</p>
          ) : (
            <ul className="divide-y divide-surface">
              {w.people.map((p) => (
                <li key={p.user_id} className="flex items-start gap-3 py-2.5">
                  <span aria-hidden className="flex h-10 w-10 shrink-0 items-center justify-center rounded-full bg-primary-soft text-sm font-semibold text-primary-dark">
                    {initials(p.full_name)}
                  </span>
                  <div className="min-w-0 flex-1">
                    <p className="flex flex-wrap items-center gap-x-2 gap-y-1">
                      <span className="text-sm font-semibold text-navy">{p.full_name}</span>
                      <Badge tone={STATE_TONES[p.state] ?? "gray"}>{STATE_LABELS[p.state] ?? p.state}</Badge>
                    </p>
                    <p className="text-sm text-body">{p.email}</p>
                    <p className="text-xs text-body">{ROLE_LABELS[p.role] ?? p.role}</p>
                  </div>
                </li>
              ))}
            </ul>
          )}
        </Panel>

        <Panel title="Counts">
          <dl className="grid grid-cols-2 gap-2 sm:grid-cols-3 lg:grid-cols-2 xl:grid-cols-3">
            {countParts(w).map((c) => (
              <div key={c.key} className="flex flex-col-reverse rounded-xl bg-surface px-3 py-2">
                <dt className="text-xs text-body">{c.label}</dt>
                <dd className="text-xl font-bold text-navy">{c.n}</dd>
              </div>
            ))}
          </dl>
          <p className="mt-3 text-sm text-body">{signInLine(w.last_team_sign_in, formatDate)}</p>
          <p className="text-xs text-body">Counts only.</p>
        </Panel>

        <Panel title="Public listings" className={agency ? "lg:col-span-2" : ""}>
          {w.listings.length === 0 ? (
            <p className="text-sm text-body">No public listings</p>
          ) : (
            <ul className="divide-y divide-surface">
              {w.listings.map((l) => {
                const body = (
                  <>
                    <span className="min-w-0 flex-1">
                      <span className="block text-sm font-semibold text-navy">{l.headline || l.slug}</span>
                      {l.town && <span className="block text-xs text-body">{l.town}</span>}
                    </span>
                    <PublicBadge why={l.not_public} />
                  </>
                );
                return (
                  <li key={l.slug}>
                    {seeListings ? (
                      <Link to={`/operator/listings/${l.slug}`} className="flex min-h-11 items-center gap-3 px-1 py-2.5 hover:bg-surface focus:outline-none focus-visible:ring-2 focus-visible:ring-primary/40">
                        {body}
                        <Icon name="chevronRight" className="h-4 w-4 shrink-0 text-body" />
                      </Link>
                    ) : (
                      <div className="flex min-h-11 items-center gap-3 px-1 py-2.5">{body}</div>
                    )}
                  </li>
                );
              })}
            </ul>
          )}
        </Panel>

        <Panel title="History" className="lg:col-span-2">
          {w.history.length === 0 ? (
            <p className="text-sm text-body">No operator actions yet</p>
          ) : (
            <ul className="divide-y divide-surface">
              {w.history.map((h) => (
                <li key={h.id} className="grid gap-x-4 gap-y-0.5 py-2.5 text-sm md:grid-cols-[7rem_1fr]">
                  <span className="text-xs text-body md:pt-0.5">{formatDate(h.created_at)}</span>
                  <span className="min-w-0">
                    <Dash />
                    <span className="font-semibold text-navy">{HISTORY_ACTION_LABELS[h.action] ?? h.action}</span>
                    <span className="text-body">{" - "}{h.operator_name || "Command line"}</span>
                    <Dash />
                    <span className="block text-body">{h.reason}</span>
                  </span>
                </li>
              ))}
            </ul>
          )}
        </Panel>
      </div>

      {dialog && <WorkspaceDialog kind={dialog} workspace={w} onClose={() => setDialog(null)} />}
    </div>
  );
}
