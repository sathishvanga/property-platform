import { useEffect, useId, useRef, useState, type FormEvent, type ReactNode } from "react";
import { fieldErrors, type FieldErrors } from "@/api/errors";
import { useAuth } from "@/auth/AuthProvider";
import { initials } from "@/layout/nav";
import { formatDate } from "@/lib/format";
import { useSendOnce } from "@/lib/useSendOnce";
import { isEmail } from "@/lib/validation";
import { Badge, Button, Card, Dialog, EmptyState, FormError, LoadError, PageHeader, Spinner, TextArea, TextField, useFocusFirstError, useToast } from "@/ui";
import { NotFound } from "../NotFound";
import { REASON_HINT, validateReason } from "./labels";
import { useAddOperator, useOperators, useRemoveOperator, type Operator } from "./queries";

/** The form both dialogs share: an optional email, then the reason every operator action needs
 * (spec D32). A refusal by the API is shown here, in its own words, with what was typed kept. */
function ReasonDialog({
  title, text, email: asksEmail = false, button, takesAway = false, mutation, send, onClose,
}: {
  title: string;
  text?: ReactNode;
  email?: boolean;
  button: string;
  takesAway?: boolean;
  mutation: { isPending: boolean; error: unknown };
  send: (values: { email: string; reason: string }) => void;
  onClose: () => void;
}) {
  const formRef = useRef<HTMLFormElement>(null);
  const [email, setEmail] = useState("");
  const [reason, setReason] = useState("");
  const [problems, setProblems] = useState<FieldErrors>({});
  const [attempt, setAttempt] = useState(0);
  useFocusFirstError(formRef, attempt);
  useEffect(() => {
    if (mutation.error) setAttempt((a) => a + 1);
  }, [mutation.error]);
  const busy = mutation.isPending;
  const server = fieldErrors(mutation.error);
  const shown = (field: string) => problems[field] ?? server[field];
  const edit = (field: string, set: (value: string) => void) => (value: string) => {
    set(value);
    setProblems((prev) => Object.fromEntries(Object.entries(prev).filter(([key]) => key !== field)));
  };
  const submit = (e: FormEvent) => {
    e.preventDefault();
    const found: FieldErrors = {};
    if (asksEmail) {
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
    send({ email: email.trim(), reason: reason.trim() });
  };
  return (
    <Dialog open title={title} onClose={busy ? () => {} : onClose}>
      <form ref={formRef} noValidate onSubmit={submit} className="space-y-3">
        {text && <p>{text}</p>}
        {asksEmail && (
          <TextField
            label="Email"
            name="email"
            type="email"
            inputMode="email"
            value={email}
            onChange={edit("email", setEmail)}
            error={shown("email")}
            hint="The exact email of someone who has signed in before."
            maxLength={320}
            autoComplete="off"
            required
          />
        )}
        <TextArea label="Reason" name="reason" value={reason} onChange={edit("reason", setReason)} error={shown("reason")} hint={REASON_HINT} maxLength={500} rows={3} required />
        <FormError error={mutation.error} fallback="That did not work. Please try again." />
        <div className="flex justify-end gap-2 pt-2">
          <Button type="button" variant="secondary" disabled={busy} onClick={onClose}>
            Cancel
          </Button>
          <Button type="submit" variant={takesAway ? "destructive" : "primary"} loading={busy}>
            {button}
          </Button>
        </div>
      </form>
    </Dialog>
  );
}

function AddDialog({ onClose }: { onClose: () => void }) {
  const toast = useToast();
  const sendOnce = useSendOnce();
  const add = useAddOperator({
    onSuccess: () => {
      toast.show("Operator added");
      onClose();
    },
  });
  return <ReasonDialog title="Add an operator" email button="Add operator" mutation={add} send={(values) => sendOnce(add, values)} onClose={onClose} />;
}

function RemoveDialog({ operator, onClose }: { operator: Operator; onClose: () => void }) {
  const toast = useToast();
  const sendOnce = useSendOnce();
  const remove = useRemoveOperator({
    onSuccess: () => {
      toast.show("Operator removed");
      onClose();
    },
  });
  return (
    <ReasonDialog
      title={`Remove ${operator.full_name} as an operator?`}
      text="They lose access to this console at once and are emailed."
      button="Remove operator"
      takesAway
      mutation={remove}
      send={({ reason }) => sendOnce(remove, { user_id: operator.user_id, reason })}
      onClose={onClose}
    />
  );
}

function OperatorRow({ operator: o, onRemove }: { operator: Operator; onRemove: () => void }) {
  const nameId = useId();
  return (
    <li className="flex flex-col gap-3 px-1 py-3 md:flex-row md:items-center">
      <div className="flex min-w-0 flex-1 items-start gap-3">
        <span aria-hidden className="flex h-10 w-10 shrink-0 items-center justify-center rounded-full bg-primary-soft text-sm font-semibold text-primary-dark">
          {initials(o.full_name)}
        </span>
        <div className="min-w-0 flex-1 [overflow-wrap:anywhere]">
          <p className="flex flex-wrap items-center gap-x-2 gap-y-1">
            <span id={nameId} className="text-sm font-semibold text-navy">{o.full_name}</span>
            {o.is_you && <Badge tone="blue">You</Badge>}
          </p>
          <p className="text-sm text-body">{o.email}</p>
          <p className="text-xs text-body">{`Granted ${formatDate(o.granted_at)} by ${o.granted_by === "Command line" ? "command line" : o.granted_by}`}</p>
        </div>
      </div>
      {/* Your own row has no button: an operator cannot remove themselves. The name is tied to
          the button, so "Remove" is never read out on its own. */}
      {!o.is_you && (
        <Button variant="destructive" className="w-full md:w-auto" aria-describedby={nameId} onClick={onRemove}>
          Remove
        </Button>
      )}
    </li>
  );
}

/** The people who can use the console (spec 9.10). Adding and removing each need a reason, and
 * the person is emailed. */
export function Operators() {
  const { canOperate } = useAuth();
  const allowed = canOperate("platform.operators.manage");
  const operators = useOperators(allowed);
  const [adding, setAdding] = useState(false);
  const [removing, setRemoving] = useState<Operator | null>(null);
  const list = useRef<HTMLUListElement>(null);
  const open = adding || removing !== null;
  const wasOpen = useRef(false);
  useEffect(() => {
    // A removed operator's row, and its button, are gone: focus goes to the list, not nowhere.
    if (!open && wasOpen.current && document.activeElement === document.body) list.current?.focus();
    wasOpen.current = open;
  }, [open]);
  if (!allowed) return <NotFound />;
  return (
    <div className="mx-auto max-w-3xl space-y-4">
      <PageHeader title="Operators" subtitle="People who can use this console" actions={<Button className="w-full md:w-auto" onClick={() => setAdding(true)}>Add an operator</Button>} />
      {operators.isPending ? (
        <Spinner />
      ) : operators.error ? (
        <LoadError error={operators.error} thing="list" onRetry={() => void operators.refetch()} />
      ) : operators.data.length === 0 ? (
        <EmptyState title="No operators" />
      ) : (
        <Card className="p-2 md:p-3">
          <ul ref={list} tabIndex={-1} aria-label="Operators" className="divide-y divide-surface outline-none">
            {operators.data.map((o) => (
              <OperatorRow key={o.user_id} operator={o} onRemove={() => setRemoving(o)} />
            ))}
          </ul>
        </Card>
      )}
      {adding && <AddDialog onClose={() => setAdding(false)} />}
      {removing && <RemoveDialog operator={removing} onClose={() => setRemoving(null)} />}
    </div>
  );
}
