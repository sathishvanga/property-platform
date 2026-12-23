import { useId, useState, type FormEvent } from "react";
import { Link } from "react-router-dom";
import { errorText, fieldErrors } from "@/api/errors";
import { useAuth } from "@/auth/AuthProvider";
import { ROLE_LABELS } from "@/layout/nav";
import { formatDate } from "@/lib/format";
import { useSendOnce } from "@/lib/useSendOnce";
import { isEmail } from "@/lib/validation";
import { Badge, Button, Card, FormError, PageHeader, Spinner, TextField, useToast } from "@/ui";
import { NotFound } from "../NotFound";
import { dateLine, STATE_LABELS, STATE_TONES } from "../people/labels";
import { KIND_LABELS } from "./labels";
import { useAccountLookup, useOperatorResend, type Account, type AccountMembership } from "./queries";

const NAME_LINK = "text-sm font-semibold text-navy underline decoration-line underline-offset-4 hover:decoration-primary";

/** One workspace the account belongs to: access facts only, and the one thing support can do. */
function MembershipRow({ membership: m, sending, busy, onResend }: { membership: AccountMembership; sending: boolean; busy: boolean; onResend: () => void }) {
  const { canOperate } = useAuth();
  const nameId = useId();
  return (
    <li className="flex flex-col gap-3 py-3 md:flex-row md:items-center">
      <div className="min-w-0 flex-1 [overflow-wrap:anywhere]">
        <p className="flex flex-wrap items-center gap-x-2 gap-y-1">
          {canOperate("platform.workspaces.view") ? (
            <Link id={nameId} to={`/operator/workspaces/${m.workspace_id}`} className={NAME_LINK}>
              {m.workspace_name}
            </Link>
          ) : (
            <span id={nameId} className="text-sm font-semibold text-navy">{m.workspace_name}</span>
          )}
          <Badge tone={STATE_TONES[m.state]}>{STATE_LABELS[m.state]}</Badge>
          {m.workspace_status === "suspended" && <Badge tone="red">Workspace suspended</Badge>}
        </p>
        <p className="mt-0.5 flex flex-col gap-x-1.5 text-sm text-body md:flex-row md:flex-wrap">
          <span>{KIND_LABELS[m.workspace_kind] ?? m.workspace_kind}</span>
          <span aria-hidden className="hidden md:inline">·</span>
          <span>{ROLE_LABELS[m.role] ?? m.role}</span>
        </p>
        <p className="text-xs text-body">{dateLine(m)}</p>
      </div>
      {m.can_resend && (
        <Button variant="secondary" className="w-full md:w-auto" loading={sending} disabled={busy} aria-describedby={nameId} onClick={onResend}>
          Resend invite
        </Button>
      )}
    </li>
  );
}

function Result({ account }: { account: Account }) {
  const headingId = useId();
  const toast = useToast();
  const sendOnce = useSendOnce();
  const resend = useOperatorResend({
    onSuccess: () => toast.show("Invite sent"),
    // No dialog is open, so the API's sentence is a toast, as on People.
    onError: (error) => toast.show(errorText(error, "Could not send the invite. Please try again."), "error"),
  });
  if (!account.found) {
    return (
      <section aria-labelledby={headingId} className="rounded-card border border-line bg-white p-4">
        <h2 id={headingId} className="text-base font-semibold text-navy">No account uses this email.</h2>
        <p className="mt-1 text-sm text-body">The person has never signed in and has not been invited.</p>
      </section>
    );
  }
  return (
    <section aria-labelledby={headingId} className="min-w-0 rounded-card border border-line bg-white p-4">
      <h2 id={headingId} className="text-base font-semibold text-navy">Account found</h2>
      <div className="mt-1 space-y-0.5 text-sm text-body [overflow-wrap:anywhere]">
        <p>{`Name: ${account.full_name?.trim() || "Not recorded"}`}</p>
        <p>{account.last_sign_in_at ? `Last signed in: ${formatDate(account.last_sign_in_at)}` : "Has never signed in"}</p>
        {account.erased && <p className="font-semibold text-navy">This person's data has been erased.</p>}
      </div>
      <h3 className="mt-4 border-t border-surface pt-3 text-sm font-semibold text-navy">Workspaces</h3>
      {account.memberships.length === 0 ? (
        <p className="mt-1 text-sm text-body">This account does not belong to any workspace.</p>
      ) : (
        <ul className="divide-y divide-surface">
          {account.memberships.map((m) => (
            <MembershipRow
              key={m.membership_id}
              membership={m}
              busy={resend.isPending}
              sending={resend.isPending && resend.variables === m.membership_id}
              onResend={() => sendOnce(resend, m.membership_id)}
            />
          ))}
        </ul>
      )}
    </section>
  );
}

/** Find an account by its exact email (spec 9.10, D36): what support needs to answer "why can't
 * they get in", and nothing of the person's records. The email is sent in the request's body and
 * is never put in the address. */
export function Accounts() {
  const { canOperate } = useAuth();
  const sendOnce = useSendOnce();
  const lookup = useAccountLookup();
  const [email, setEmail] = useState("");
  const [problem, setProblem] = useState<string>();
  if (!canOperate("platform.accounts.lookup")) return <NotFound />;

  const submit = (e: FormEvent) => {
    e.preventDefault();
    if (!isEmail(email)) {
      setProblem("Enter an email address");
      lookup.reset();
      return;
    }
    sendOnce(lookup, email.trim());
  };
  // A result is about the email that was sent: once the field changes it no longer is, so it goes.
  const edit = (value: string) => {
    setEmail(value);
    setProblem(undefined);
    if (!lookup.isPending) lookup.reset();
  };
  const server = fieldErrors(lookup.error).email;
  return (
    <div className="mx-auto max-w-3xl space-y-4">
      <PageHeader title="Account lookup" />
      <p className="text-sm text-body">Type the exact email of the person. Every lookup is recorded.</p>
      <Card>
        <form noValidate onSubmit={submit} className="space-y-3">
          <div className="flex flex-col gap-3 md:flex-row md:items-start">
            <div className="min-w-0 flex-1">
              <TextField label="Email" name="email" type="email" inputMode="email" value={email} onChange={edit} error={problem ?? server} maxLength={320} autoComplete="off" required />
            </div>
            {/* The top margin lines the button up with the field, under its label. */}
            <Button type="submit" loading={lookup.isPending} className="w-full md:mt-6 md:w-auto">
              Look up
            </Button>
          </div>
          <FormError error={lookup.error} fallback="Could not look up this email. Please try again." />
        </form>
      </Card>
      <div aria-live="polite">
        {lookup.isPending && <Spinner />}
        {lookup.data && <Result key={lookup.submittedAt} account={lookup.data} />}
      </div>
    </div>
  );
}
