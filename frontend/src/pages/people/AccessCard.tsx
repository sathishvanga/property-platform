import { useId, useRef } from "react";
import { Link } from "react-router-dom";
import type { components } from "@/api/schema";
import { useAuth } from "@/auth/AuthProvider";
import { useSelfManaged } from "@/auth/workspace";
import { ROLE_LABELS } from "@/layout/nav";
import { formatDate } from "@/lib/format";
import { useFocusFallback } from "@/lib/useFocusFallback";
import { Badge, Card } from "@/ui";
import { dateLine, historyLabel, STATE_LABELS, STATE_TONES } from "./labels";
import { RefusedGone, useRowActions } from "./PeopleDialogs";
import { PeopleRowActions, rowActions, type ActionTarget } from "./PeopleRow";

type Person = components["schemas"]["PersonOut"];

/** Each role the person holds or held here: its state in words, the same line of dates as People
 * and the same actions (spec 9.5). An erased person keeps the record and has no actions. */
export function AccessCard({ person }: { person: Person }) {
  const { me, can, activeMembership } = useAuth();
  const selfManaged = useSelfManaged();
  const nameId = useId();
  const rows = useRowActions(activeMembership?.agency_name ?? "this workspace");
  const you = person.user_id === me?.user.id;
  // "Remove access" becomes "Restore access" once it is done, so the button that opened the
  // question is gone: focus goes to the list of roles, not nowhere.
  const list = useRef<HTMLUListElement>(null);
  useFocusFallback(rows.dialog !== null, list);
  return (
    <Card title="Access">
      {/* What each action button is about, for a screen reader: the person, not only "Remove access". */}
      <span id={nameId} hidden>
        {person.full_name || person.email || "This person"}
      </span>
      {rows.refused && !person.access.some((a) => a.membership_id === rows.refused?.membership_id) && <RefusedGone refused={rows.refused} />}
      {person.access.length === 0 ? (
        <p className="text-sm text-body">No current access.</p>
      ) : (
        <ul ref={list} tabIndex={-1} aria-label="Access" className="divide-y divide-surface outline-none">
          {person.access.map((a) => {
            const target: ActionTarget = { membership_id: a.membership_id, full_name: person.full_name, email: person.email ?? "", role: a.role, state: a.state, is_you: you };
            const actions = person.erased ? [] : rowActions(target, can, selfManaged);
            return (
              <li key={a.membership_id} className="py-3 first:pt-0 last:pb-0">
                <div className="md:flex md:items-center md:gap-4">
                <div className="min-w-0 flex-1">
                  <p className="flex flex-wrap items-center gap-2">
                    <span className="text-sm font-semibold text-navy">{ROLE_LABELS[a.role] ?? a.role}</span>
                    <Badge tone={STATE_TONES[a.state] ?? "gray"}>{STATE_LABELS[a.state] ?? a.state}</Badge>
                  </p>
                  <p className="mt-0.5 text-xs text-body">{dateLine(a)}</p>
                </div>
                <PeopleRowActions
                  actions={actions}
                  onAction={(action) => rows.start(action, target)}
                  sending={rows.sending?.target.membership_id === a.membership_id ? rows.sending.action : null}
                  busy={rows.busy}
                  describedBy={nameId}
                />
                </div>
                {/* An invite is sent with no question, so its refusal is said here, in the API's words. */}
                {rows.refused?.membership_id === a.membership_id && (
                  <p role="alert" className="mt-2 rounded-xl bg-red-50 px-3 py-2 text-sm font-medium text-red-700">
                    {rows.refused.text}
                  </p>
                )}
              </li>
            );
          })}
        </ul>
      )}
      {you && !person.erased && (
        <p className="mt-3 text-xs text-body">
          This is you. To leave, open{" "}
          <Link to="/profile" className="font-semibold text-primary underline">
            Profile
          </Link>
          .
        </p>
      )}
      {rows.dialog}
    </Card>
  );
}

/** Who changed this person's access, and when: "{date} - {what} - {by}", newest first as the API sends it. */
export function AccessHistoryCard({ person }: { person: Person }) {
  return (
    <Card title="Access history">
      {person.history.length === 0 ? (
        <p className="text-sm text-body">No access changes recorded</p>
      ) : (
        <ul className="divide-y divide-surface">
          {person.history.map((h, i) => (
            <li key={`${h.at}-${h.action}-${i}`} className="py-2 text-sm text-body first:pt-0 last:pb-0">
              {formatDate(h.at)} - <span className="font-semibold text-navy">{historyLabel(h.action, h.role)}</span>
              {h.by_name && ` - ${h.by_name}`}
            </li>
          ))}
        </ul>
      )}
    </Card>
  );
}
