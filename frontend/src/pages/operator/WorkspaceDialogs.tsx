import { useRef, useState, type FormEvent, type ReactNode } from "react";
import type { FieldErrors } from "@/api/errors";
import { useFormErrors } from "@/lib/useFormErrors";
import { useSendOnce } from "@/lib/useSendOnce";
import { isEmail } from "@/lib/validation";
import { Button, Dialog, FormError, TextArea, TextField, useToast } from "@/ui";
import { actionResult, REASON_HINT, validateReason } from "./labels";
import { useWorkspaceAction, type OperatorActionResult, type OperatorWorkspace, type WorkspaceAction } from "./queries";
import { SameNameWarning } from "./SameNameWarning";

export type DialogKind = "approve" | "refuse" | "withdraw" | "suspend" | "reinstate" | "admin";

/** Spec 9.10, word for word. `takesAway` marks an action that takes something from the workspace. */
const COPY: Record<DialogKind, { title: (name: string) => string; text: ReactNode; button: string; takesAway?: boolean }> = {
  approve: {
    title: (n) => `Approve advertising for ${n}?`,
    text: "Its listings can be public from now. Its admins are emailed. Only operators see this reason.",
    button: "Approve",
  },
  refuse: {
    title: (n) => `Refuse advertising for ${n}?`,
    text: (
      <>
        Its listings stay off the public site. <strong className="font-semibold text-navy">Its admins will read this reason</strong>, so say what they need to change.
      </>
    ),
    button: "Refuse",
    takesAway: true,
  },
  // The same request as a refusal, for a workspace that is advertising now: its listings are
  // live, so the words say that they leave the site, not that they stay off it (spec D67).
  withdraw: {
    title: (n) => `Withdraw approval for ${n}?`,
    text: (
      <>
        Its listings leave the public site at once. <strong className="font-semibold text-navy">Its admins will read this reason</strong>, so say what they need to change.
      </>
    ),
    button: "Withdraw approval",
    takesAway: true,
  },
  suspend: {
    title: (n) => `Suspend ${n}?`,
    text: (
      <>
        Its listings leave the public site at once. Its people can sign in and read, but cannot change anything.{" "}
        <strong className="font-semibold text-navy">Its admins will read this reason.</strong>
      </>
    ),
    button: "Suspend",
    takesAway: true,
  },
  reinstate: {
    title: (n) => `Reinstate ${n}?`,
    text: "Its people can work again and its listings return if it can advertise. Only operators see this reason.",
    button: "Reinstate",
  },
  admin: {
    title: (n) => `Invite an admin to ${n}`,
    text: "Use this when an agency has no admin who can sign in. The agency's admins, if any, are told.",
    button: "Invite admin",
  },
};

/** What the toast says once an action is done, and in which tone. "Invite sent" is said only
 * when the invite email really went (spec D63); an email that could not be sent is never good news. */
function resultToast(kind: DialogKind, result: OperatorActionResult, email: string): [string, "info" | "error"] {
  if (kind !== "admin") return [actionResult(result), result.emails_failed > 0 ? "error" : "info"];
  const failed = result.emails_failed;
  if (result.invite_email_sent === false) return [`The invite email to ${email} could not be sent. Send it again from Account lookup in a few minutes.`, "error"];
  // A member of staff was made an admin at once: nobody was invited.
  const person = result.workspace.people.find((p) => p.email.toLowerCase() === email.toLowerCase());
  if (result.invite_email_sent == null && person?.state === "active") {
    const said = `${person.full_name} was already on the team and is now an admin`;
    return failed > 0 ? [`${said}. ${failed} ${failed === 1 ? "email" : "emails"} to the agency's admins could not be sent.`, "error"] : [said, "info"];
  }
  // The invite went, but an email telling the agency's admins did not.
  return failed > 0 ? [actionResult(result), "error"] : ["Invite sent", "info"];
}

/** One dialog for every operator action on a workspace: each needs a reason (spec D32). It is
 * rendered only while open, so it always starts empty. A refusal by the API is shown here, in
 * the API's own words, and what was typed is kept. */
export function WorkspaceDialog({ kind, workspace, onClose }: { kind: DialogKind; workspace: OperatorWorkspace; onClose: () => void }) {
  const toast = useToast();
  const sendOnce = useSendOnce();
  const formRef = useRef<HTMLFormElement>(null);
  const [reason, setReason] = useState("");
  const [fullName, setFullName] = useState("");
  const [email, setEmail] = useState("");
  // The name on listings as it was when the dialog opened: an approval is of the name the
  // operator read, so a name changed since is refused by the API and never approved unseen.
  const [shownLabel] = useState(workspace.public_label);
  const act = useWorkspaceAction(workspace.id, {
    onSuccess: (result) => {
      toast.show(...resultToast(kind, result, email.trim()));
      onClose();
    },
  });
  const { errors, touch, check } = useFormErrors(act.error, formRef);

  const copy = COPY[kind];
  const busy = act.isPending;
  // The workspace is read again after a refusal: when its name on listings is no longer the one
  // this dialog shows, Approve would be refused every time, so it says so and stops.
  const renamed = kind === "approve" && workspace.public_label !== shownLabel;
  // A message under a field goes as soon as the operator starts to put the field right.
  const edit = (field: string, set: (value: string) => void) => (value: string) => {
    set(value);
    touch(field);
  };

  const submit = (e: FormEvent) => {
    e.preventDefault();
    const found: FieldErrors = {};
    if (kind === "admin") {
      if (!fullName.trim()) found.full_name = "Enter their full name";
      if (!email.trim()) found.email = "Enter their email address";
      else if (!isEmail(email)) found.email = "Enter an email address";
    }
    const reasonProblem = validateReason(reason);
    if (reasonProblem) found.reason = reasonProblem;
    if (renamed || !check(found)) return;
    const text = reason.trim();
    const action: WorkspaceAction =
      kind === "approve"
        ? { kind: "advertising", decision: "approve", reason: text, public_label: shownLabel }
        : kind === "refuse" || kind === "withdraw"
          ? { kind: "advertising", decision: "refuse", reason: text }
          : kind === "admin"
            ? { kind: "admins", reason: text, email: email.trim(), full_name: fullName.trim() }
            : { kind, reason: text };
    sendOnce(act, action);
  };

  return (
    <Dialog open form title={copy.title(workspace.name)} onClose={busy ? () => {} : onClose}>
      <form ref={formRef} noValidate onSubmit={submit} className="space-y-3">
        <p>{copy.text}</p>
        {kind === "approve" && (
          <>
            <p className="rounded-xl bg-surface px-3 py-2 text-navy [overflow-wrap:anywhere]">
              Name shown on listings: <strong className="font-semibold">{shownLabel}</strong>
            </p>
            <SameNameWarning count={workspace.same_name_workspaces} />
            {renamed && (
              <p role="status" className="rounded-xl bg-amber-50 px-3 py-2 font-medium text-navy [overflow-wrap:anywhere]">
                The name is now: <strong className="font-semibold">{workspace.public_label}</strong>. Close this and open it again to approve it.
              </p>
            )}
          </>
        )}
        {kind === "admin" && (
          <>
            <TextField label="Full name" name="full_name" value={fullName} onChange={edit("full_name", setFullName)} error={errors.full_name} maxLength={200} autoComplete="off" required />
            <TextField label="Email" name="email" type="email" inputMode="email" value={email} onChange={edit("email", setEmail)} error={errors.email} maxLength={320} autoComplete="off" required />
          </>
        )}
        <TextArea label="Reason" name="reason" value={reason} onChange={edit("reason", setReason)} error={errors.reason} hint={REASON_HINT} maxLength={500} rows={3} required />
        <FormError error={act.error} fallback="That did not work. Please try again." />
        <div className="flex justify-end gap-2 pt-2">
          <Button type="button" variant="secondary" disabled={busy} onClick={onClose}>
            Cancel
          </Button>
          <Button type="submit" variant={copy.takesAway ? "destructive" : "primary"} loading={busy} disabled={renamed}>
            {copy.button}
          </Button>
        </div>
      </form>
    </Dialog>
  );
}
