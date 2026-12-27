import { useId, useRef, useState, type FormEvent } from "react";
import type { FieldErrors } from "@/api/errors";
import { useFormErrors } from "@/lib/useFormErrors";
import { useSendOnce } from "@/lib/useSendOnce";
import { isEmail } from "@/lib/validation";
import { Button, CheckboxField, Dialog, FormError, TextField, useToast } from "@/ui";
import { INVITE_ROLES, TENANT_INVITE_NOTE, type InviteRole } from "./labels";
import { noEmailSent } from "./PeopleDialogs";
import { useInvite } from "./queries";

/** Invite someone (spec 9.4). `roles` are the roles this person may invite; `initial` follows the
 * tab it was opened from. Rendered only while open, so it always starts empty. */
export function InviteDialog({ roles, initial, onClose }: { roles: InviteRole[]; initial: InviteRole; onClose: () => void }) {
  const id = useId();
  const toast = useToast();
  const sendOnce = useSendOnce();
  const formRef = useRef<HTMLFormElement>(null);
  const [role, setRole] = useState<InviteRole>(roles.includes(initial) ? initial : roles[0]);
  const [fullName, setFullName] = useState("");
  const [email, setEmail] = useState("");
  const [sendNow, setSendNow] = useState(true);
  const invite = useInvite((member, body) => {
    // "Invite sent" only when an email really went (spec D63): asking again within ten minutes,
    // or an email that could not be sent, adds the person and sends nothing.
    if (!body.send_invite) toast.show(`${member.full_name} added. They have not been invited.`);
    else if (member.email_sent) toast.show(`Invite sent to ${member.email}`);
    else toast.show(noEmailSent(member.full_name, member.email), "error");
    onClose();
  });
  const form = useFormErrors(invite.error, formRef);

  // Only a landlord can be added without an invite.
  const send = role !== "landlord" || sendNow;
  const edit = (field: string, set: (value: string) => void) => (value: string) => {
    set(value);
    form.touch(field);
  };
  const busy = invite.isPending;

  const submit = (e: FormEvent) => {
    e.preventDefault();
    const found: FieldErrors = {};
    if (!fullName.trim()) found.full_name = "Enter their full name";
    if (!email.trim()) found.email = "Enter their email address";
    else if (!isEmail(email)) found.email = "Enter an email address";
    if (form.check(found)) sendOnce(invite, { full_name: fullName.trim(), email: email.trim(), role, send_invite: send });
  };

  return (
    <Dialog open panel title="Invite someone" onClose={busy ? () => {} : onClose}>
      <form ref={formRef} noValidate onSubmit={submit} className="space-y-3">
        <fieldset>
          <legend className="text-sm font-semibold text-navy">Role</legend>
          <div className="mt-1 space-y-2">
            {INVITE_ROLES.filter((r) => roles.includes(r.role)).map((r) => {
              const checked = role === r.role;
              return (
                <label
                  key={r.role}
                  className={`flex cursor-pointer items-start gap-3 rounded-xl border p-3 ${checked ? "border-primary bg-primary-soft" : "border-line bg-white hover:bg-surface"}`}
                >
                  <input
                    type="radio"
                    name="role"
                    value={r.role}
                    checked={checked}
                    onChange={() => setRole(r.role)}
                    aria-labelledby={`${id}-${r.role}-title`}
                    aria-describedby={`${id}-${r.role}-help`}
                    className="mt-0.5 h-5 w-5 shrink-0 accent-primary"
                  />
                  <span className="min-w-0">
                    <span id={`${id}-${r.role}-title`} className="block text-sm font-semibold text-navy">{r.title}</span>
                    <span id={`${id}-${r.role}-help`} className="block text-xs text-body">{r.help}</span>
                  </span>
                </label>
              );
            })}
          </div>
          <p className="mt-2 text-xs text-body">{TENANT_INVITE_NOTE}</p>
        </fieldset>
        <TextField label="Full name" name="full_name" value={fullName} onChange={edit("full_name", setFullName)} error={form.errors.full_name} maxLength={200} required autoComplete="off" />
        <TextField label="Email" name="email" type="email" inputMode="email" value={email} onChange={edit("email", setEmail)} error={form.errors.email} maxLength={320} required autoComplete="off" />
        {role === "landlord" && (
          <CheckboxField
            label="Send the invite now"
            name="send_invite"
            checked={sendNow}
            onChange={setSendNow}
            hint="Untick to add the landlord to your records without giving them access yet."
          />
        )}
        <FormError error={invite.error} fallback="Could not send the invite. Please try again." />
        <div className="flex justify-end gap-2 pt-2">
          <Button type="button" variant="secondary" disabled={busy} onClick={onClose}>
            Cancel
          </Button>
          <Button type="submit" loading={busy}>
            {send ? "Send invite" : "Add landlord"}
          </Button>
        </div>
        {/* No number of days: how long an invite lasts is the API's setting, and the row shows the date. */}
        {send && <p className="text-right text-xs text-body">The invite can be used until the date shown on their row.</p>}
      </form>
    </Dialog>
  );
}
