import { useRef, useState, type FormEvent } from "react";
import { useNavigate } from "react-router-dom";
import type { FieldErrors } from "@/api/errors";
import { useAuth } from "@/auth/AuthProvider";
import { useFormErrors } from "@/lib/useFormErrors";
import { useSendOnce } from "@/lib/useSendOnce";
import { isEmail } from "@/lib/validation";
import { Button, Card, FormError, PageHeader, TextArea, TextField, useToast } from "@/ui";
import { NotFound } from "../NotFound";
import { actionResult, REASON_HINT, validateReason } from "./labels";
import { useCreateAgency, type NewAgency } from "./queries";

const EMPTY: NewAgency = { name: "", public_label: "", admin_full_name: "", admin_email: "", reason: "" };
const LIST = "/operator/workspaces";

/** What can be checked before sending, in the API's own words where it has them (spec 8.4). */
function validate(v: NewAgency): FieldErrors {
  const found: FieldErrors = {};
  const length = (text: string) => text.trim().length;
  if (!v.name.trim()) found.name = "Enter the agency's name";
  else if (length(v.name) < 2 || length(v.name) > 120) found.name = "Enter between 2 and 120 characters";
  if (!v.public_label.trim()) found.public_label = "Enter the name shown on listings";
  else if (length(v.public_label) < 2 || length(v.public_label) > 80) found.public_label = "Enter between 2 and 80 characters";
  if (!v.admin_full_name.trim()) found.admin_full_name = "Enter the admin's full name";
  if (!v.admin_email.trim()) found.admin_email = "Enter the admin's email address";
  else if (!isEmail(v.admin_email)) found.admin_email = "Enter an email address";
  const reason = validateReason(v.reason);
  if (reason) found.reason = reason;
  return found;
}

/** An agency made for someone who cannot sign up themselves (spec D34): it starts like any
 * other, waiting to advertise, and its first admin is sent an ordinary invite. */
export function CreateAgency() {
  const { canOperate } = useAuth();
  const navigate = useNavigate();
  const toast = useToast();
  const sendOnce = useSendOnce();
  const formRef = useRef<HTMLFormElement>(null);
  const [values, setValues] = useState<NewAgency>(EMPTY);
  const create = useCreateAgency({
    onSuccess: (result) => {
      // The agency is made either way; an invite that did not go is said in so many words (spec D63).
      if (result.invite_email_sent === false) {
        toast.show(`The agency was created, but the invite email to ${values.admin_email.trim()} could not be sent. Send it again from Account lookup in a few minutes.`, "error");
      } else {
        toast.show(actionResult(result), result.emails_failed > 0 ? "error" : "info");
      }
      navigate(`${LIST}/${result.workspace.id}`, { replace: true });
    },
  });
  // A message under a field, the form's own or the API's, stays until that field is edited.
  const { errors, touch, check } = useFormErrors(create.error, formRef);
  if (!canOperate("platform.workspaces.manage")) return <NotFound />;

  const field = (key: keyof NewAgency) => ({
    name: key,
    value: values[key],
    error: errors[key],
    required: true,
    onChange: (value: string) => {
      setValues((prev) => ({ ...prev, [key]: value }));
      touch(key);
    },
  });

  const submit = (e: FormEvent) => {
    e.preventDefault();
    if (!check(validate(values))) return;
    sendOnce(create, {
      name: values.name.trim(),
      public_label: values.public_label.trim(),
      admin_full_name: values.admin_full_name.trim(),
      admin_email: values.admin_email.trim(),
      reason: values.reason.trim(),
    });
  };

  return (
    <div className="max-w-2xl space-y-4">
      <PageHeader title="Create an agency for someone" back={LIST} />
      <p className="text-sm text-body">The agency starts waiting to advertise, like any other. The admin is sent an invite.</p>
      <form ref={formRef} noValidate onSubmit={submit} className="space-y-4">
        <Card>
          <div className="space-y-3">
            <TextField label="Agency name" maxLength={120} autoComplete="off" {...field("name")} />
            <TextField label="Name shown on listings" maxLength={80} autoComplete="off" {...field("public_label")} />
            <TextField label="Admin's full name" maxLength={200} autoComplete="off" {...field("admin_full_name")} />
            <TextField label="Admin's email" type="email" inputMode="email" maxLength={320} autoComplete="off" {...field("admin_email")} />
            <TextArea label="Reason" hint={REASON_HINT} maxLength={500} rows={3} {...field("reason")} />
          </div>
        </Card>
        <FormError error={create.error} fallback="Could not create the agency. Please try again." />
        <div className="flex flex-col-reverse gap-2 md:flex-row md:justify-end">
          <Button type="button" variant="secondary" disabled={create.isPending} onClick={() => navigate(LIST)}>
            Cancel
          </Button>
          <Button type="submit" loading={create.isPending}>
            Create agency
          </Button>
        </div>
      </form>
    </div>
  );
}
