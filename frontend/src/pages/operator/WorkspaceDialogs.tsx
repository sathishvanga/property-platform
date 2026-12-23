import { useEffect, useRef, useState, type FormEvent, type ReactNode } from "react";
import { fieldErrors, type FieldErrors } from "@/api/errors";
import { useSendOnce } from "@/lib/useSendOnce";
import { isEmail } from "@/lib/validation";
import { Button, Dialog, FormError, TextArea, TextField, useFocusFirstError, useToast } from "@/ui";
import { actionResult, REASON_HINT, validateReason } from "./labels";
import { useWorkspaceAction, type OperatorWorkspace, type WorkspaceAction } from "./queries";
import { SameNameWarning } from "./SameNameWarning";

export type DialogKind = "approve" | "refuse" | "suspend" | "reinstate" | "admin";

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
  const [problems, setProblems] = useState<FieldErrors>({});
  const [attempt, setAttempt] = useState(0);
  // The name on listings as it was when the dialog opened: an approval is of the name the
  // operator read, so a name changed since is refused by the API and never approved unseen.
  const [shownLabel] = useState(workspace.public_label);
  useFocusFirstError(formRef, attempt);
  const act = useWorkspaceAction(workspace.id, {
    onSuccess: (result) => {
      if (kind === "admin") {
        const person = result.workspace.people.find((p) => p.email.toLowerCase() === email.trim().toLowerCase());
        toast.show(person?.state === "active" ? `${person.full_name} was already on the team and is now an admin` : "Invite sent");
      } else {
        toast.show(actionResult(result), result.emails_failed > 0 ? "error" : "info");
      }
      onClose();
    },
  });
  useEffect(() => {
    if (act.error) setAttempt((a) => a + 1);
  }, [act.error]);

  const copy = COPY[kind];
  const busy = act.isPending;
  const server = fieldErrors(act.error);
  const shown = (field: string) => problems[field] ?? server[field];
  // A message of this form's own goes as soon as the operator starts to put the field right.
  const edit = (field: string, set: (value: string) => void) => (value: string) => {
    set(value);
    setProblems((prev) => Object.fromEntries(Object.entries(prev).filter(([key]) => key !== field)));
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
    setProblems(found);
    if (Object.keys(found).length > 0) {
      setAttempt((a) => a + 1);
      return;
    }
    const text = reason.trim();
    const action: WorkspaceAction =
      kind === "approve"
        ? { kind: "advertising", decision: "approve", reason: text, public_label: shownLabel }
        : kind === "refuse"
          ? { kind: "advertising", decision: "refuse", reason: text }
          : kind === "admin"
            ? { kind: "admins", reason: text, email: email.trim(), full_name: fullName.trim() }
            : { kind, reason: text };
    sendOnce(act, action);
  };

  return (
    <Dialog open title={copy.title(workspace.name)} onClose={busy ? () => {} : onClose}>
      <form ref={formRef} noValidate onSubmit={submit} className="space-y-3">
        <p>{copy.text}</p>
        {kind === "approve" && (
          <>
            <p className="rounded-xl bg-surface px-3 py-2 text-navy [overflow-wrap:anywhere]">
              Name shown on listings: <strong className="font-semibold">{shownLabel}</strong>
            </p>
            <SameNameWarning count={workspace.same_name_workspaces} />
          </>
        )}
        {kind === "admin" && (
          <>
            <TextField label="Full name" name="full_name" value={fullName} onChange={edit("full_name", setFullName)} error={shown("full_name")} maxLength={200} autoComplete="off" required />
            <TextField label="Email" name="email" type="email" inputMode="email" value={email} onChange={edit("email", setEmail)} error={shown("email")} maxLength={320} autoComplete="off" required />
          </>
        )}
        <TextArea label="Reason" name="reason" value={reason} onChange={edit("reason", setReason)} error={shown("reason")} hint={REASON_HINT} maxLength={500} rows={3} required />
        <FormError error={act.error} fallback="That did not work. Please try again." />
        <div className="flex justify-end gap-2 pt-2">
          <Button type="button" variant="secondary" disabled={busy} onClick={onClose}>
            Cancel
          </Button>
          <Button type="submit" variant={copy.takesAway ? "destructive" : "primary"} loading={busy}>
            {copy.button}
          </Button>
        </div>
      </form>
    </Dialog>
  );
}
