import { useId, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { initials, ROLE_LABELS } from "@/layout/nav";
import { useWide } from "@/lib/useWide";
import { Badge, Button, TAP_TARGET } from "@/ui";
import { countLine, dateLine, STATE_LABELS, STATE_TONES, type PeopleGroup, type PeopleState } from "./labels";
import type { MemberAction } from "./queries";

export type RowAction = MemberAction;
/** What an action needs to know about the access it acts on: a row of People, or one role on the person page. */
export type ActionTarget = { membership_id: string; full_name: string; email: string; role: string; state: PeopleState; is_you?: boolean };

export const ACTION_LABELS: Record<RowAction, string> = {
  send: "Send invite",
  resend: "Resend invite",
  cancel: "Cancel invite",
  remove_record: "Remove",
  remove: "Remove access",
  restore: "Restore access",
  make_admin: "Make admin",
  make_staff: "Make staff",
};
const TAKES_AWAY = new Set<RowAction>(["cancel", "remove_record", "remove"]);

const TEAM = new Set(["agency_admin", "agency_staff"]);
const PEOPLE = new Set(["landlord", "tenant"]);

/** The actions offered on someone's access (spec 9.4, D27). The API decides again on every
 * request. Your own row has none (you leave from Profile), and nor has an applicant's or an owner's. */
export function rowActions(row: Pick<ActionTarget, "role" | "state" | "is_you">, can: (permission: string) => boolean, selfManaged: boolean): RowAction[] {
  const team = TEAM.has(row.role);
  if (row.is_you || !(team || PEOPLE.has(row.role))) return [];
  // The team is an admin matter; landlords and tenants are for everyone who manages people.
  const invite = team ? can("staff.invite") : can("people.manage");
  const remove = team ? can("staff.remove") : can("people.manage");
  const out: RowAction[] = [];
  if (row.state === "not_invited") {
    if (invite) out.push("send");
    if (remove) out.push("remove_record");
  } else if (row.state === "invited" || row.state === "invite_expired") {
    if (invite) out.push("resend");
    if (remove) out.push("cancel");
  } else if (row.state === "active") {
    if (team && !selfManaged && can("staff.invite") && can("staff.remove")) out.push(row.role === "agency_admin" ? "make_staff" : "make_admin");
    if (remove) out.push("remove");
  } else if (row.state === "removed" && invite) {
    out.push("restore"); // restoring sends a new invite, so it needs the invite permission
  }
  return out;
}

/** The actions of one row: on the row on a wide screen, behind one Actions button on a small one
 * (spec 13). `describedBy` names the person, so "Remove access" is never read out on its own. */
export function PeopleRowActions({
  actions, onAction, sending, busy = false, describedBy, className = "mt-3",
}: { actions: RowAction[]; onAction: (action: RowAction) => void; sending?: RowAction | null; busy?: boolean; describedBy?: string; className?: string }) {
  const wide = useWide();
  const [open, setOpen] = useState(false);
  const toggle = useRef<HTMLButtonElement>(null);
  const menuId = useId();
  if (actions.length === 0) return null;
  if (wide) {
    return (
      <div className="flex shrink-0 flex-wrap justify-end gap-1">
        {actions.map((a) => (
          <Button key={a} variant={TAKES_AWAY.has(a) ? "destructive" : "ghost"} loading={sending === a} disabled={busy} aria-describedby={describedBy} onClick={() => onAction(a)}>
            {ACTION_LABELS[a]}
          </Button>
        ))}
      </div>
    );
  }
  const choose = (a: RowAction) => {
    setOpen(false);
    // Focus goes back to the button that stays, so a dialog that opens next can return it there.
    toggle.current?.focus();
    onAction(a);
  };
  return (
    <div className={className}>
      <Button
        ref={toggle}
        variant="secondary"
        aria-expanded={open}
        aria-controls={menuId}
        aria-describedby={describedBy}
        loading={Boolean(sending)}
        disabled={busy}
        onClick={() => setOpen((o) => !o)}
      >
        Actions
      </Button>
      {open && (
        <div id={menuId} role="group" aria-label="Actions" className="mt-2 flex flex-col gap-2">
          {actions.map((a) => (
            <Button key={a} variant={TAKES_AWAY.has(a) ? "destructive" : "secondary"} className="w-full" disabled={busy} aria-describedby={describedBy} onClick={() => choose(a)}>
              {ACTION_LABELS[a]}
            </Button>
          ))}
        </div>
      )}
    </div>
  );
}

type Row = ActionTarget & { user_id: string; invited_at?: string | null; invite_expires_at?: string | null; since: string; properties: number; tenancies: number };

export function PeopleRow({
  row, group, actions, onAction, sending, busy, refused,
}: {
  row: Row;
  group: PeopleGroup;
  actions: RowAction[];
  onAction: (action: RowAction) => void;
  sending?: RowAction | null;
  busy?: boolean;
  /** Why the last action on this row was refused, in the API's words, when it had no dialog to say so. */
  refused?: string | null;
}) {
  const nameId = useId();
  // Until a person accepts, the workspace has only what it typed, and the name may be empty
  // (spec D47): the email is then what the row goes by, and it is not written twice.
  const name = row.full_name || row.email || "No name";
  const counts = countLine(group, row);
  return (
    <li className="px-1 py-3">
      <div className="md:flex md:items-center md:gap-4">
        <div className="flex min-w-0 flex-1 items-start gap-3">
          <span aria-hidden className="flex h-10 w-10 shrink-0 items-center justify-center rounded-full bg-primary-soft text-sm font-bold text-primary-dark">
            {initials(name)}
          </span>
          <div className="min-w-0 flex-1">
            <p className="flex flex-wrap items-center gap-x-2 gap-y-1">
              <Link id={nameId} to={`/people/${row.user_id}`} className={`${TAP_TARGET} text-sm font-semibold text-navy underline decoration-line underline-offset-4 hover:decoration-primary [overflow-wrap:anywhere]`}>
                {name}
              </Link>
              {row.is_you && <Badge tone="blue">You</Badge>}
              <Badge tone={STATE_TONES[row.state] ?? "gray"}>{STATE_LABELS[row.state] ?? row.state}</Badge>
            </p>
            {row.full_name && <p className="mt-0.5 text-sm text-body [overflow-wrap:anywhere]">{row.email}</p>}
            {/* One line with dots between on a wide screen; a line each on a small one, where a dot would be left hanging. */}
            <p className="mt-0.5 flex flex-col gap-x-1.5 text-xs text-body md:flex-row md:flex-wrap">
              <span className="font-semibold text-navy">{ROLE_LABELS[row.role] ?? row.role}</span>
              <span aria-hidden className="hidden md:inline">·</span>
              <span>{dateLine(row)}</span>
              {counts && (
                <>
                  <span aria-hidden className="hidden md:inline">·</span>
                  <span>{counts}</span>
                </>
              )}
            </p>
          </div>
        </div>
        {/* On a small screen the Actions button lines up with the text, past the initials. */}
        <PeopleRowActions actions={actions} onAction={onAction} sending={sending} busy={busy} describedBy={nameId} className="mt-3 pl-[52px]" />
      </div>
      {refused && (
        <p role="alert" className="ml-[52px] mt-2 rounded-xl bg-red-50 px-3 py-2 text-sm font-medium text-red-700">
          {refused}
        </p>
      )}
    </li>
  );
}
