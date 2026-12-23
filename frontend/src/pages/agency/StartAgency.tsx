import { useMutation } from "@tanstack/react-query";
import { useEffect, useRef, useState, type FormEvent } from "react";
import { Link, useNavigate } from "react-router-dom";
import { api } from "@/api/client";
import { ApiError, fieldErrors, unwrap, type FieldErrors } from "@/api/errors";
import { useAuth } from "@/auth/AuthProvider";
import { Icon } from "@/layout/Icon";
import { useSendOnce } from "@/lib/useSendOnce";
import { Button, CheckboxField, FormError, useFocusFirstError, useToast } from "@/ui";
import { AgencyFields } from "./AgencyFields";
import { agencyBody, EMPTY_AGENCY, validateAgency, type AgencyValues } from "./agencyForm";

const isAgencyLimit = (error: unknown) => error instanceof ApiError && error.problem.type === "agency-limit";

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
  const [clientErrors, setClientErrors] = useState<FieldErrors>({});
  // Fields changed since the last answer: their message from the API no longer describes them.
  const [changed, setChanged] = useState<string[]>([]);
  const [attempt, setAttempt] = useState(0);
  useFocusFirstError(formRef, attempt);
  useEffect(() => heading.current?.focus(), []);

  const create = useMutation({
    networkMode: "always",
    mutationFn: async () => {
      const body = { ...agencyBody(values), accept_terms: true };
      const created = unwrap(await api.POST("/api/v1/agencies", { body }));
      await switchMembership(created.membership_id);
    },
    onSuccess: () => {
      toast.show("Your agency is ready");
      navigate("/home", { replace: true });
    },
  });
  // After the answer is on the screen, so that focus can go to the first field the API refused.
  useEffect(() => {
    if (create.error) setAttempt((a) => a + 1);
  }, [create.error]);

  const without = (all: FieldErrors, keys: string[]) => Object.fromEntries(Object.entries(all).filter(([k]) => !keys.includes(k)));
  const errors: FieldErrors = { ...without(fieldErrors(create.error), changed), ...clientErrors };
  // A message goes as soon as the person starts to put the field right.
  const touch = (key: string) => {
    setClientErrors((prev) => without(prev, [key]));
    setChanged((prev) => (prev.includes(key) ? prev : [...prev, key]));
  };
  const set = (key: keyof AgencyValues, value: string) => {
    setValues((prev) => ({ ...prev, [key]: value }));
    touch(key);
  };

  const submit = (e: FormEvent) => {
    e.preventDefault();
    const found = validateAgency(values, { terms });
    setClientErrors(found);
    if (Object.keys(found).length > 0) {
      setAttempt((a) => a + 1);
      return;
    }
    setChanged([]);
    sendOnce(create);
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
        <AgencyFields values={values} errors={errors} onChange={set} title="Your agency" />
        <CheckboxField
          name="accept_terms"
          checked={terms}
          required
          onChange={(v) => {
            setTerms(v);
            touch("accept_terms");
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
        <FormError error={create.error} fallback="Could not create your agency. Please try again." />
        {isAgencyLimit(create.error) && me?.support_email && (
          <p className="text-sm text-body">
            Contact support: <a className="font-semibold text-primary underline" href={`mailto:${me.support_email}`}>{me.support_email}</a>
          </p>
        )}
        <Button type="submit" className="w-full" loading={create.isPending}>
          Create agency
        </Button>
      </form>
    </div>
  );
}
