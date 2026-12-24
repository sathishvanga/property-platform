import { useMutation } from "@tanstack/react-query";
import { useEffect, useRef, useState, type FormEvent } from "react";
import { useLocation } from "react-router-dom";
import { api } from "@/api/client";
import { fieldErrors, unwrap, type FieldErrors } from "@/api/errors";
import { useAuth } from "@/auth/AuthProvider";
import { loginRedirect } from "@/auth/loginRedirect";
import { todayIso } from "@/lib/format";
import { toOptions } from "@/lib/labels";
import { Button, Card, DateField, FormError, SelectField, TextArea, TextField, useFocusFirstError } from "@/ui";
import { DAY_PART_LABELS } from "../viewings/labels";
import { useOpenAsApplicant } from "./useOpenAsApplicant";
import { MAX_TIMES, lastPreferredDate, validateRequest, type PreferredRow, type RequestValues } from "../viewings/validate";

type DayPart = "morning" | "afternoon" | "evening";
const PART_OPTIONS = toOptions(DAY_PART_LABELS);
let keyCounter = 0;
const nextKey = () => `t${(keyCounter += 1)}`;
const blankRow = (): PreferredRow => ({ key: nextKey(), date: "", part: "morning" });

/** Spec 2026-12-16 viewings, 4.1: the "Request a viewing" card on /apply/:slug (anchor #viewing). */
export function ViewingRequestCard({ slug, agencyName }: { slug: string; agencyName: string }) {
  const { me } = useAuth();
  const { hash } = useLocation();
  const ref = useRef<HTMLDivElement>(null);
  const linked = hash === "#viewing";
  useEffect(() => {
    if (linked) ref.current?.scrollIntoView?.({ block: "start" });
  }, [linked]);
  return (
    <div id="viewing" ref={ref}>
      {me ? <RequestViewing slug={slug} agencyName={agencyName} startOpen={linked} /> : <SignedOut slug={slug} />}
    </div>
  );
}

function SignedOut({ slug }: { slug: string }) {
  return (
    <Card title="Request a viewing">
      <p className="text-sm text-body">Sign in or create an account to request a viewing. You'll come straight back here afterwards.</p>
      <Button className="mt-3 w-full md:w-auto" onClick={() => loginRedirect.go(`/apply/${slug}#viewing`)}>Sign in to request a viewing</Button>
    </Card>
  );
}

function RequestViewing({ slug, agencyName, startOpen }: { slug: string; agencyName: string; startOpen: boolean }) {
  const { me, refresh } = useAuth();
  const formRef = useRef<HTMLFormElement>(null);
  const [open, setOpen] = useState(startOpen);
  const [sent, setSent] = useState(false);
  const [values, setValues] = useState<RequestValues>(() => ({
    fullName: me?.user.full_name ?? "",
    times: [blankRow()],
    phone: "",
    message: "",
  }));
  const [clientErrors, setClientErrors] = useState<FieldErrors>({});
  const [attempt, setAttempt] = useState(0);
  useFocusFirstError(formRef, attempt);
  const today = todayIso();

  const submit = useMutation({
    mutationFn: async () =>
      unwrap(
        await api.POST("/api/v1/viewings/request/{slug}", {
          params: { path: { slug } },
          body: {
            full_name: values.fullName.trim(),
            preferred_times: values.times.map((t) => ({ date: t.date, part: t.part as DayPart })),
            phone: values.phone.trim() || null,
            message: values.message.trim() || null,
          },
        }),
      ),
    onSuccess: async () => {
      setSent(true); // the viewing exists whatever happens to the refresh below
      await refresh(); // the request made the person an applicant of this agency
    },
    onError: () => setAttempt((a) => a + 1),
  });
  const viewings = useOpenAsApplicant(agencyName, "/my-viewings", "Could not open your viewings");
  const errors: FieldErrors = { ...fieldErrors(submit.error), ...clientErrors };
  const patchRow = (i: number, change: Partial<PreferredRow>) =>
    setValues((prev) => ({ ...prev, times: prev.times.map((t, k) => (k === i ? { ...t, ...change } : t)) }));

  const onSubmit = (e: FormEvent) => {
    e.preventDefault();
    const found = validateRequest(values, today);
    setClientErrors(found);
    if (Object.keys(found).length > 0) {
      setAttempt((a) => a + 1);
      return;
    }
    submit.mutate();
  };

  if (sent) {
    return (
      <Card title="Request a viewing">
        <p role="status" className="text-sm font-semibold text-navy">
          Viewing requested. The agent or landlord will offer a time, which will appear under My viewings.
        </p>
        {/* Loading until the refresh has picked up the applicant role. */}
        <Button variant="secondary" className="mt-3 w-full md:w-auto" loading={submit.isPending || viewings.isPending} onClick={() => viewings.mutate()}>
          View my viewings
        </Button>
      </Card>
    );
  }
  if (!open) {
    return (
      <Card title="Request a viewing">
        <p className="text-sm text-body">Ask the agent or landlord to show you round. You can apply with or without a viewing.</p>
        <Button variant="secondary" className="mt-3 w-full md:w-auto" aria-expanded={false} onClick={() => setOpen(true)}>Request a viewing</Button>
      </Card>
    );
  }
  return (
    <Card title="Request a viewing">
      <form ref={formRef} noValidate onSubmit={onSubmit} className="space-y-3">
        <TextField label="Your full name" name="full_name" value={values.fullName} onChange={(fullName) => setValues((p) => ({ ...p, fullName }))} error={errors.full_name} hint="This is also the name on your account." maxLength={200} autoComplete="name" required />
        <div className="space-y-3">
          <p className="text-sm font-semibold text-navy">When could you come? Choose up to {MAX_TIMES} times.</p>
          {errors.preferred_times && <p role="alert" className="text-xs font-semibold text-red-700">{errors.preferred_times}</p>}
          {values.times.map((t, i) => (
            <fieldset key={t.key} className="grid gap-3 rounded-xl border border-line p-3 md:grid-cols-[1fr_1fr_auto] md:items-end">
              <legend className="px-1 text-sm font-semibold text-navy">Preferred time {i + 1}</legend>
              <DateField label="Date" name={`preferred_times.${i}.date`} value={t.date} min={today} max={lastPreferredDate(today)} onChange={(date) => patchRow(i, { date })} error={errors[`preferred_times.${i}.date`]} required />
              <SelectField label="Part of the day" name={`preferred_times.${i}.part`} value={t.part} options={PART_OPTIONS} onChange={(part) => patchRow(i, { part })} error={errors[`preferred_times.${i}.part`]} />
              {values.times.length > 1 && (
                <Button type="button" variant="ghost" aria-label={`Remove preferred time ${i + 1}`} onClick={() => setValues((p) => ({ ...p, times: p.times.filter((_, k) => k !== i) }))}>Remove</Button>
              )}
            </fieldset>
          ))}
          <Button type="button" variant="secondary" disabled={values.times.length >= MAX_TIMES} onClick={() => setValues((p) => ({ ...p, times: [...p.times, blankRow()] }))}>
            Add another time
          </Button>
        </div>
        <TextField label="Phone number (optional)" name="phone" type="tel" value={values.phone} onChange={(phone) => setValues((p) => ({ ...p, phone }))} error={errors.phone} hint="Saved to your account" maxLength={20} autoComplete="tel" />
        <TextArea label="Message (optional)" name="message" value={values.message} onChange={(message) => setValues((p) => ({ ...p, message }))} error={errors.message} maxLength={1000} rows={3} />
        <FormError error={submit.error} fallback="Could not send your request. Please try again." />
        <Button type="submit" className="w-full md:w-auto" loading={submit.isPending}>Request viewing</Button>
      </form>
    </Card>
  );
}
