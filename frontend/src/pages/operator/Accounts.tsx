import { useId, useState, type FormEvent } from "react";
import { Link } from "react-router-dom";
import { errorText, fieldErrors } from "@/api/errors";
import { useAuth } from "@/auth/AuthProvider";
import { ROLE_LABELS } from "@/layout/nav";
import { formatDate } from "@/lib/format";
import { useSendOnce } from "@/lib/useSendOnce";
import { isEmail } from "@/lib/validation";
import { Badge, Button, Card, FormError, PageHeader, Spinner, TextField, TAP_TARGET, useToast } from "@/ui";
import { NotFound } from "../NotFound";
import { dateLine, STATE_LABELS, STATE_TONES } from "../people/labels";
import { KIND_LABELS } from "./labels";
import { useAccountLookup, useOperatorResend, type Account, type AccountMembership } from "./queries";

const NAME_LINK = `${TAP_TARGET} text-sm font-semibold text-navy underline decoration-line underline-offset-4 hover:decoration-primary`;

/** Why an invite that is waiting or expired cannot be sent again (`can_resend` false, spec D54).
 * The API refuses the same two cases with its own sentences; these say so before a press. */
function noResendReason(m: AccountMembership, erased: boolean): string {
  if (erased) return "No invite can be sent: this person's data has been erased.";
  if (m.workspace_status === "suspended") return "No invite can be sent while the workspace is suspended. Reinstate it first.";
  return "This invite cannot be sent again.";
}

/** What a resend from this page came to, kept beside the row it was for. */
type Resent = { membership_id: string; email_sent: boolean };

/** One workspace the account belongs to: access facts only, and the one thing support can do. */
function MembershipRow({
  membership: m, email, erased, resent, refusal, sending, busy, onResend,
}: {
  membership: AccountMembership;
  email: string;
  erased: boolean;
  resent: boolean;
  /** Why the last press on this row did nothing, in the API's words or this page's. */
  refusal: string | null;
  sending: boolean;
  busy: boolean;
  onResend: () => void;
}) {
  const { canOperate } = useAuth();
  const nameId = useId();
  // A lookup is a recorded action and is not run again after a resend, so the row is changed
  // here: the invite is waiting again. The new dates are on the workspace's People page.
  const state = resent ? "invited" : m.state;
  const waiting = m.state === "invited" || m.state === "invite_expired";
  return (
    <li className="py-3">
      <div className="flex flex-col gap-3 md:flex-row md:items-center">
        <div className="min-w-0 flex-1 [overflow-wrap:anywhere]">
          <p className="flex flex-wrap items-center gap-x-2 gap-y-1">
            {canOperate("platform.workspaces.view") ? (
              <Link id={nameId} to={`/operator/workspaces/${m.workspace_id}`} className={NAME_LINK}>
                {m.workspace_name}
              </Link>
            ) : (
              <span id={nameId} className="text-sm font-semibold text-navy">{m.workspace_name}</span>
            )}
            <Badge tone={STATE_TONES[state]}>{STATE_LABELS[state]}</Badge>
            {m.workspace_status === "suspended" && <Badge tone="red">Workspace suspended</Badge>}
          </p>
          <p className="mt-0.5 flex flex-col gap-x-1.5 text-sm text-body md:flex-row md:flex-wrap">
            <span>{KIND_LABELS[m.workspace_kind] ?? m.workspace_kind}</span>
            <span aria-hidden className="hidden md:inline">·</span>
            <span>{ROLE_LABELS[m.role] ?? m.role}</span>
          </p>
          <p className="text-xs text-body">{resent ? `A new invite was sent to ${email} just now.` : dateLine(m)}</p>
          {waiting && !m.can_resend && <p className="mt-1 text-sm text-body">{noResendReason(m, erased)}</p>}
        </div>
        {m.can_resend && !resent && (
          <Button variant="secondary" className="w-full md:w-auto" loading={sending} disabled={busy} aria-describedby={nameId} onClick={onResend}>
            Resend invite
          </Button>
        )}
      </div>
      {/* No dialog is open, so a refusal is said here, where it stays to be read. */}
      {refusal && (
        <p role="alert" className="mt-2 rounded-xl bg-red-50 px-3 py-2 text-sm font-medium text-red-700">
          {refusal}
        </p>
      )}
    </li>
  );
}

function Result({ account, email }: { account: Account; email: string }) {
  const headingId = useId();
  const toast = useToast();
  const sendOnce = useSendOnce();
  const [sent, setSent] = useState<Resent[]>([]);
  const resend = useOperatorResend({
    onSuccess: (result, membership_id) => {
      setSent((prev) => [...prev.filter((r) => r.membership_id !== membership_id), { membership_id, ...result }]);
      // "Invite sent" only when an email really went (spec D63).
      if (result.email_sent) toast.show(`Invite sent to ${email}`);
    },
  });
  /** What to say under a row: the API's refusal of the last press, or that no email went. */
  const refusalFor = (membership_id: string): string | null => {
    if (resend.variables !== membership_id) return null;
    if (resend.isError) return errorText(resend.error, "Could not send the invite. Please try again.");
    if (resend.data?.email_sent === false) return `No new email was sent to ${email} yet. Try Resend invite in a few minutes.`;
    return null;
  };
  // The result names the email it is about, so it can never be read as being about another.
  if (!account.found) {
    return (
      <section aria-labelledby={headingId} className="min-w-0 rounded-card border border-line bg-white p-4 [overflow-wrap:anywhere]">
        <h2 id={headingId} className="text-base font-semibold text-navy">{`No account uses ${email}`}</h2>
        <p className="mt-1 text-sm text-body">The person has never signed in and has not been invited.</p>
      </section>
    );
  }
  return (
    <section aria-labelledby={headingId} className="min-w-0 rounded-card border border-line bg-white p-4">
      <h2 id={headingId} className="text-base font-semibold text-navy [overflow-wrap:anywhere]">{`Account found for ${email}`}</h2>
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
              email={email}
              erased={account.erased}
              resent={sent.some((r) => r.membership_id === m.membership_id && r.email_sent)}
              refusal={refusalFor(m.membership_id)}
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
      if (!lookup.isPending) lookup.reset();
      return;
    }
    sendOnce(lookup, email.trim());
  };
  const edit = (value: string) => {
    setEmail(value);
    setProblem(undefined);
    if (!lookup.isPending) lookup.reset();
  };
  // An answer is about the email that was sent. It is shown only while that is still the email
  // in the field, so an answer that arrives after the field was edited is never shown beside
  // another email (and "Resend invite" can never act on the wrong person).
  const asked = lookup.variables;
  const current = asked !== undefined && asked === email.trim();
  const error = current ? lookup.error : null;
  const server = fieldErrors(error).email;
  return (
    <div className="max-w-3xl space-y-4">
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
          <FormError error={error} fallback="Could not look up this email. Please try again." />
        </form>
      </Card>
      <div aria-live="polite">
        {lookup.isPending && <Spinner />}
        {current && lookup.data && <Result key={lookup.submittedAt} account={lookup.data} email={asked} />}
      </div>
    </div>
  );
}
