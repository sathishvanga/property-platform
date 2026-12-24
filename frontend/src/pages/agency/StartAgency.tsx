import { useMutation } from "@tanstack/react-query";
import { useEffect, useRef, useState, type FormEvent } from "react";
import { useNavigate } from "react-router-dom";
import { api } from "@/api/client";
import { ApiError, unwrap } from "@/api/errors";
import { useAuth } from "@/auth/AuthProvider";
import { adminAgencies, publicPage } from "@/auth/workspace";
import { useFormErrors } from "@/lib/useFormErrors";
import { useSendOnce } from "@/lib/useSendOnce";
import { BackLink, Button, CheckboxField, FormError, Notice, useToast } from "@/ui";
import { AgencyFields } from "./AgencyFields";
import { agencyBody, EMPTY_AGENCY, validateAgency, type AgencyValues } from "./agencyForm";

const isAgencyLimit = (error: unknown) => error instanceof ApiError && error.problem.type === "agency-limit";
/** The agency was created and opening it failed (a dropped connection, a busy session store). */
class NotOpened extends Error {}
const NOT_OPENED = "Your agency was created but could not be opened. Try again.";

/** The agencies the person already runs, each with the way into it (spec D79). It stops nobody
 * from setting up another; it is there so that nobody does so by accident, for example after a
 * reload of a page that said the agency could not be opened. */
function YourAgencies() {
  const { me, switchMembership } = useAuth();
  const navigate = useNavigate();
  const sendOnce = useSendOnce();
  const open = useMutation({
    networkMode: "always",
    mutationFn: switchMembership,
    onSuccess: () => navigate("/home", { replace: true }),
  });
  const agencies = adminAgencies(me);
  if (agencies.length === 0) return null;
  return (
    <Notice label="Your agencies">
      <ul className="space-y-2">
        {agencies.map((m) => (
          <li key={m.id} className="flex flex-col gap-2 md:flex-row md:items-center md:justify-between">
            <span className="min-w-0 font-semibold text-navy">You already have an agency called {m.agency_name}</span>
            <Button variant="secondary" className="shrink-0" aria-label={`Open ${m.agency_name}`} loading={open.isPending && open.variables === m.id} disabled={open.isPending} onClick={() => sendOnce(open, m.id)}>
              Open
            </Button>
          </li>
        ))}
      </ul>
      <FormError error={open.error} fallback="Could not open the agency. Please try again." />
    </Notice>
  );
}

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
        <BackLink to="/" />
        <div className="min-w-0 flex-1">
          <h1 ref={heading} tabIndex={-1} className="text-2xl font-bold text-navy outline-none">Set up your letting agency</h1>
          <p className="mt-1 text-sm text-body">This takes about two minutes. You will be the admin and can invite your team straight away.</p>
        </div>
      </div>
      {/* Not once this form is making one: that agency is opened by the form itself. */}
      {!made && !create.isPending && <YourAgencies />}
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
                <a href={publicPage(me, "/terms")} target="_blank" rel="noreferrer" className="text-primary underline">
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
