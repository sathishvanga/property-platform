import { useMutation } from "@tanstack/react-query";
import { useRef, useState, type ReactNode } from "react";
import { errorText } from "@/api/errors";
import { useFocusMessage } from "@/lib/useFocusFallback";
import { useSendOnce } from "@/lib/useSendOnce";
import { Button, Dialog, FormError, useToast } from "@/ui";
import type { PeopleGroup } from "./labels";
import type { ActionTarget, RowAction } from "./PeopleRow";
import { memberAction, useReloadPeople, useResendPending } from "./queries";

type Confirm = { title: (name: string) => string; text: (name: string, workspace: string) => string; yes: string; no: string; takesAway?: boolean };

/** The questions asked before an action (spec 9.4, word for word). Sending an invite asks nothing. */
export const CONFIRMS: Partial<Record<RowAction, Confirm>> = {
  remove: {
    title: () => "Remove access?",
    text: (name, workspace) => `${name} will no longer be able to open ${workspace}. Their records stay. You can restore their access later.`,
    yes: "Remove access",
    no: "Keep",
    takesAway: true,
  },
  // The spec gives no words for removing someone who was never invited: they have no access to lose.
  remove_record: {
    title: (name) => `Remove ${name}?`,
    text: (name) => `${name} was added but never invited, so nothing changes for them. Their records stay. You can restore them later, which sends them an invite.`,
    yes: "Remove",
    no: "Keep",
    takesAway: true,
  },
  cancel: {
    title: () => "Cancel this invite?",
    text: (name) => `${name} will not be able to join with the invite they were sent.`,
    yes: "Cancel invite",
    no: "Keep",
    takesAway: true,
  },
  make_admin: {
    title: (name) => `Make ${name} an admin?`,
    text: () => "Admins can do everything, including inviting and removing team members.",
    yes: "Make admin",
    no: "Cancel",
  },
  make_staff: {
    title: (name) => `Make ${name} staff?`,
    text: () => "They will no longer be able to invite or remove team members or change agency settings.",
    yes: "Make staff",
    no: "Cancel",
  },
  restore: {
    title: () => "Restore access?",
    text: (name) => `${name} will be sent a new invite.`,
    yes: "Restore access",
    no: "Cancel",
  },
};

/** What the person reads once the action is done. */
export const DONE: Record<RowAction, (name: string, email: string) => string> = {
  send: (name, email) => `Invite sent to ${email || name}`,
  resend: (name, email) => `Invite sent to ${email || name}`,
  cancel: () => "Invite cancelled",
  remove_record: (name) => `${name} removed`,
  remove: () => "Access removed",
  restore: (name) => `${name} has been sent a new invite`,
  make_admin: (name) => `${name} is now an admin`,
  make_staff: (name) => `${name} is now staff`,
};

/** The action went through but no invite email left (spec D63): never "Invite sent". */
export const noEmailSent = (name: string, email: string) => `No new email was sent to ${email || name} yet. Try Resend invite in a few minutes.`;

type Job = { action: RowAction; target: ActionTarget };
const nameOf = (target: ActionTarget) => target.full_name || target.email || "This person";

export type Refused = { membership_id: string; name: string; text: string };

/** A refusal about someone whose row the re-read took away: said where the list is, by name,
 * and given the focus that went with the row (spec D84). */
export function RefusedGone({ refused }: { refused: Refused }) {
  const message = useRef<HTMLParagraphElement>(null);
  useFocusMessage(refused.membership_id, message);
  return (
    <p ref={message} tabIndex={-1} role="alert" className="rounded-xl bg-red-50 px-3 py-2 text-sm font-medium text-red-700 outline-none [overflow-wrap:anywhere]">
      {refused.name}: {refused.text}
    </p>
  );
}

/** Runs the actions of People and the person page: at once for an invite, after a question for
 * the rest. One action runs at a time; `busy` says so, `sending` says which, and `dialog` is the
 * question to render. A refusal is shown in the API's own words and stays until the next action:
 * in the question when one is open, and otherwise as `refused`, for the screen to show on the
 * row it is about. After a refusal the lists are read again, because the row was out of date. */
export function useRowActions(workspace: string): {
  start: (action: RowAction, target: ActionTarget) => void;
  busy: boolean;
  sending: Job | null;
  refused: Refused | null;
  dialog: ReactNode;
} {
  const reload = useReloadPeople();
  const toast = useToast();
  const sendOnce = useSendOnce();
  const [asking, setAsking] = useState<Job | null>(null);
  const act = useMutation({
    networkMode: "always",
    mutationFn: ({ action, target }: Job) => memberAction(action, target.membership_id),
    onSuccess: async (result, { action, target }) => {
      await reload();
      setAsking(null);
      if (result.email_sent === false) toast.show(noEmailSent(nameOf(target), target.email), "error");
      else toast.show(DONE[action](nameOf(target), target.email));
    },
    onError: () => void reload(),
  });
  const busy = act.isPending;
  const start = (action: RowAction, target: ActionTarget) => {
    if (busy) return;
    if (!CONFIRMS[action]) return sendOnce(act, { action, target });
    act.reset();
    setAsking({ action, target });
  };
  const confirm = asking ? CONFIRMS[asking.action] : undefined;
  const close = () => setAsking(null);
  // An invite is sent with no question, so its refusal has no dialog to be shown in.
  const refused =
    act.isError && act.variables && !CONFIRMS[act.variables.action]
      ? { membership_id: act.variables.target.membership_id, name: nameOf(act.variables.target), text: errorText(act.error, "Could not send the invite. Please try again.") }
      : null;
  const dialog =
    asking && confirm ? (
      <Dialog
        open
        title={confirm.title(nameOf(asking.target))}
        onClose={busy ? () => {} : close}
        actions={
          <>
            <Button variant="secondary" disabled={busy} onClick={close}>
              {confirm.no}
            </Button>
            <Button variant={confirm.takesAway ? "destructive" : "primary"} loading={busy} onClick={() => sendOnce(act, asking)}>
              {confirm.yes}
            </Button>
          </>
        }
      >
        <div className="space-y-3">
          <p>{confirm.text(nameOf(asking.target), workspace)}</p>
          <FormError error={act.error} fallback="That did not work. Please try again." />
        </div>
      </Dialog>
    ) : null;
  return { start, busy, sending: busy ? (act.variables ?? null) : null, refused, dialog };
}

/** "3 sent, 1 skipped because they were sent one in the last 10 minutes, 2 could not be sent" */
export function resendAllResult(r: { sent: number; skipped: number; failed: number }): string {
  return [
    `${r.sent} sent`,
    r.skipped > 0 ? `${r.skipped} skipped because they were sent one in the last 10 minutes` : "",
    r.failed > 0 ? `${r.failed} could not be sent` : "",
  ]
    .filter(Boolean)
    .join(", ");
}

export function ResendAllDialog({ group, count, onClose }: { group: PeopleGroup; count: number; onClose: () => void }) {
  const toast = useToast();
  const sendOnce = useSendOnce();
  const resend = useResendPending((result) => {
    // Nothing sent is not good news, whatever the reason.
    toast.show(resendAllResult(result), result.sent === 0 ? "error" : "info");
    onClose();
  });
  const busy = resend.isPending;
  return (
    <Dialog
      open
      title="Resend all pending invites?"
      onClose={busy ? () => {} : onClose}
      actions={
        <>
          <Button variant="secondary" disabled={busy} onClick={onClose}>
            Cancel
          </Button>
          <Button loading={busy} onClick={() => sendOnce(resend, group)}>
            Resend all
          </Button>
        </>
      }
    >
      <div className="space-y-3">
        <p>{count === 1 ? "1 person will be sent a new invite." : `${count} people will be sent a new invite.`} Earlier invites stop working.</p>
        <FormError error={resend.error} fallback="Could not resend the invites. Please try again." />
      </div>
    </Dialog>
  );
}
