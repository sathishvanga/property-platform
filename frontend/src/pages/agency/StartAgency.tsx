import { useMutation } from "@tanstack/react-query";
import { useEffect, useRef, useState, type FormEvent } from "react";
import { Link, useNavigate } from "react-router-dom";
import { api } from "@/api/client";
import { ApiError, unwrap } from "@/api/errors";
import { useAuth } from "@/auth/AuthProvider";
import { Icon } from "@/layout/Icon";
import { useFormErrors } from "@/lib/useFormErrors";
import { useSendOnce } from "@/lib/useSendOnce";
import { Button, CheckboxField, FormError, useToast } from "@/ui";
import { AgencyFields } from "./AgencyFields";
import { agencyBody, EMPTY_AGENCY, validateAgency, type AgencyValues } from "./agencyForm";

const isAgencyLimit = (error: unknown) => error instanceof ApiError && error.problem.type === "agency-limit";
/** The agency was created and opening it failed (a dropped connection, a busy session store). */
class NotOpened extends Error {}
const NOT_OPENED = "Your agency was created but could not be opened. Try again.";

/** Spec 9.2, D1 to D4: one form, and the person is the admin of a working agency at once. */
export function StartAgency() {
  const { me, switchMembership } = useAuth();
  const navigate = useNavigate();
  const toast = useToast();
  const sendOnce = useSendOnce();
  const formRef = useRef<HTMLFormElement>(null);
  const heading = useRef<HTMLHeadingElement>(null);
  const [values, setValues] = useState<AgencyValues>(EMPTY_AGENCY);
  const [terms, setTerms] = useState(false);
  // The membership of the agency this form has made. Once it is set the agency exists, so a
  // failure to open it is tried again by itself and never by creating a second agency. (An
  // answer to the create request that never arrives cannot be told from here.)
  const madeId = useRef<string>();
  const [made, setMade] = useState(false);
  useEffect(() => heading.current?.focus(), []);

  const create = useMutation({
    networkMode: "always",
    mutationFn: async () => {
      if (!madeId.current) {
        const body = { ...agencyBody(values), accept_terms: true };
        madeId.current = unwrap(await api.POST("/api/v1/agencies", { body })).membership_id;
        setMade(true);
      }
      try {
        await switchMembership(madeId.current);
      } catch {
        throw new NotOpened();
      }
    },
    onSuccess: () => {
      toast.show("Your agency is ready");
      navigate("/home", { replace: true });
    },
  });
  const form = useFormErrors(create.error, formRef);
  const errors = form.errors;
  const set = <K extends keyof AgencyValues>(key: K, value: AgencyValues[K]) => {
    setValues((prev) => ({ ...prev, [key]: value }));
    form.touch(key);
  };

  const submit = (e: FormEvent) => {
    e.preventDefault();
    // The agency is made: what is left is to open it, and the form is no longer sent.
    if (made || form.check(validateAgency(values, { terms }))) sendOnce(create);
  };

  return (
    <div className="mx-auto max-w-xl space-y-4 p-6">
      <div className="flex items-start gap-3">
        <Link to="/" aria-label="Back" className="flex h-11 w-11 shrink-0 items-center justify-center rounded-xl border border-line bg-white text-navy hover:bg-surface">
          <Icon name="chevronLeft" />
        </Link>
        <div className="min-w-0 flex-1">
          <h1 ref={heading} tabIndex={-1} className="text-2xl font-bold text-navy outline-none">Set up your letting agency</h1>
          <p className="mt-1 text-sm text-body">This takes about two minutes. You will be the admin and can invite your team straight away.</p>
        </div>
      </div>
      <form ref={formRef} noValidate onSubmit={submit} className="space-y-4">
        {/* Once the agency exists the fields are read only: it is changed in Agency settings. */}
        <fieldset disabled={made} className="min-w-0 space-y-4">
          <AgencyFields values={values} errors={errors} onChange={set} title="Your agency" />
          <CheckboxField
            name="accept_terms"
            checked={terms}
            required
            onChange={(v) => {
              setTerms(v);
              form.touch("accept_terms");
            }}
            error={errors.accept_terms}
            label={
              <>
                I agree to the{" "}
                <a href="/terms" target="_blank" rel="noreferrer" className="text-primary underline">
                  terms of use
                </a>
              </>
            }
          />
        </fieldset>
        {create.error instanceof NotOpened ? (
          <p role="alert" className="rounded-xl bg-red-50 px-3 py-2 text-sm font-medium text-red-700">{NOT_OPENED}</p>
        ) : (
          <FormError error={create.error} fallback="Could not create your agency. Please try again." />
        )}
        {isAgencyLimit(create.error) && me?.support_email && (
          <p className="text-sm text-body">
            Contact support: <a className="font-semibold text-primary underline" href={`mailto:${me.support_email}`}>{me.support_email}</a>
          </p>
        )}
        <Button type="submit" className="w-full" loading={create.isPending}>
          {made ? "Try again" : "Create agency"}
        </Button>
      </form>
    </div>
  );
}
