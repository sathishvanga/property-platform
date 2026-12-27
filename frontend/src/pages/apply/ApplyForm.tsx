import { useMutation } from "@tanstack/react-query";
import { useRef, useState, type FormEvent } from "react";
import { api } from "@/api/client";
import type { components } from "@/api/schema";
import { fieldErrors, unwrap, type FieldErrors } from "@/api/errors";
import { useAuth } from "@/auth/AuthProvider";
import { MAX_INCOME_PENCE, poundsToPence, todayIso } from "@/lib/format";
import { EMPLOYMENT_STATUS_LABELS, toOptions } from "@/lib/labels";
import { isEmail } from "@/lib/validation";
import { Button, Card, CheckboxField, DateField, FormError, LeaveGuard, SelectField, TextArea, TextField, useFocusFirstError } from "@/ui";

type ApplyIn = components["schemas"]["ApplyIn"];
type Employment = ApplyIn["lead"]["employment_status"];

export type Joint = { key: string; fullName: string; email: string; employment: string; income: string };
export type Occupier = { key: string; fullName: string; email: string };
export type ApplyValues = {
  moveIn: string;
  children: string;
  hasPets: boolean;
  petsDetail: string;
  message: string;
  lead: { fullName: string; employment: string; income: string };
  joint: Joint[];
  occupiers: Occupier[];
};

export const MAX_PEOPLE = 10;
const EMPLOYMENT_OPTIONS = [{ value: "", label: "Choose" }, ...toOptions(EMPLOYMENT_STATUS_LABELS)];
const CHILDREN = /^\d{1,2}$/;
let keyCounter = 0;
const nextKey = () => `p${(keyCounter += 1)}`;

function incomeError(value: string): string | null {
  if (!value.trim()) return null;
  const pence = poundsToPence(value);
  return pence === null || pence > MAX_INCOME_PENCE ? "Enter an amount in pounds, like 32000" : null;
}

export function validateApplication(v: ApplyValues, ctx: { today: string; myEmail: string }): FieldErrors {
  const errors: FieldErrors = {};
  if (!v.moveIn) errors.move_in_date = "Choose your move-in date";
  else if (v.moveIn < ctx.today) errors.move_in_date = "The move-in date can't be in the past";
  if (!CHILDREN.test(v.children) || Number(v.children) > 20) errors.children_count = "Enter a number from 0 to 20";
  if (v.hasPets && !v.petsDetail.trim()) errors.pets_detail = "Tell us what pets you have";
  if (!v.lead.fullName.trim()) errors["lead.full_name"] = "Enter your full name";
  if (!v.lead.employment) errors["lead.employment_status"] = "Choose your employment status";
  const leadIncome = incomeError(v.lead.income);
  if (leadIncome) errors["lead.annual_income_pence"] = leadIncome;

  const seen = new Set<string>([ctx.myEmail.trim().toLowerCase()]);
  const checkEmail = (email: string, key: string) => {
    const normal = email.trim().toLowerCase();
    if (normal === ctx.myEmail.trim().toLowerCase()) errors[key] = "Use a different email from your own";
    else if (seen.has(normal)) errors[key] = "Each person needs their own email address";
    seen.add(normal);
  };
  v.joint.forEach((j, i) => {
    if (!j.fullName.trim()) errors[`joint_applicants.${i}.full_name`] = "Enter their full name";
    if (!j.employment) errors[`joint_applicants.${i}.employment_status`] = "Choose their employment status";
    if (!isEmail(j.email)) errors[`joint_applicants.${i}.email`] = "Enter a valid email address, like name@example.com";
    else checkEmail(j.email, `joint_applicants.${i}.email`);
    const income = incomeError(j.income);
    if (income) errors[`joint_applicants.${i}.annual_income_pence`] = income;
  });
  v.occupiers.forEach((o, i) => {
    if (!o.fullName.trim()) errors[`occupiers.${i}.full_name`] = "Enter their full name";
    if (o.email.trim()) {
      if (!isEmail(o.email)) errors[`occupiers.${i}.email`] = "Enter a valid email address, or leave it blank";
      else checkEmail(o.email, `occupiers.${i}.email`);
    }
  });
  if (1 + v.joint.length + v.occupiers.length > MAX_PEOPLE) errors.people = `An application can include at most ${MAX_PEOPLE} people, including you`;
  return errors;
}

function toBody(v: ApplyValues): ApplyIn {
  const income = (value: string) => (value.trim() ? poundsToPence(value) : null);
  return {
    move_in_date: v.moveIn,
    children_count: Number(v.children),
    has_pets: v.hasPets,
    pets_detail: v.hasPets ? v.petsDetail.trim() : null,
    message: v.message.trim() || null,
    lead: { full_name: v.lead.fullName.trim(), employment_status: v.lead.employment as Employment, annual_income_pence: income(v.lead.income) },
    joint_applicants: v.joint.map((j) => ({
      full_name: j.fullName.trim(),
      email: j.email.trim(),
      employment_status: j.employment as Employment,
      annual_income_pence: income(j.income),
    })),
    occupiers: v.occupiers.map((o) => ({ full_name: o.fullName.trim(), email: o.email.trim() || null })),
  };
}

export function ApplyForm({ slug, onSubmitted }: { slug: string; onSubmitted: () => Promise<void> | void }) {
  const { me } = useAuth();
  const formRef = useRef<HTMLFormElement>(null);
  const [values, setValues] = useState<ApplyValues>(() => ({
    moveIn: "",
    children: "0",
    hasPets: false,
    petsDetail: "",
    message: "",
    lead: { fullName: me?.user.full_name ?? "", employment: "", income: "" },
    joint: [],
    occupiers: [],
  }));
  const [clientErrors, setClientErrors] = useState<FieldErrors>({});
  const [attempt, setAttempt] = useState(0);
  useFocusFirstError(formRef, attempt);

  const submit = useMutation({
    mutationFn: async () => unwrap(await api.POST("/api/v1/apply/{slug}", { params: { path: { slug } }, body: toBody(values) })),
    onSuccess: () => onSubmitted(),
    onError: () => setAttempt((a) => a + 1),
  });
  const errors: FieldErrors = { ...fieldErrors(submit.error), ...clientErrors };
  const people = 1 + values.joint.length + values.occupiers.length;
  const full = people >= MAX_PEOPLE;

  const patch = (change: Partial<ApplyValues>) => setValues((prev) => ({ ...prev, ...change }));
  const patchLead = (change: Partial<ApplyValues["lead"]>) => setValues((prev) => ({ ...prev, lead: { ...prev.lead, ...change } }));
  const patchJoint = (i: number, change: Partial<Joint>) =>
    setValues((prev) => ({ ...prev, joint: prev.joint.map((j, k) => (k === i ? { ...j, ...change } : j)) }));
  const patchOccupier = (i: number, change: Partial<Occupier>) =>
    setValues((prev) => ({ ...prev, occupiers: prev.occupiers.map((o, k) => (k === i ? { ...o, ...change } : o)) }));

  const onSubmit = (e: FormEvent) => {
    e.preventDefault();
    const found = validateApplication(values, { today: todayIso(), myEmail: me?.user.email ?? "" });
    setClientErrors(found);
    if (Object.keys(found).length > 0) {
      setAttempt((a) => a + 1);
      return;
    }
    submit.mutate();
  };

  return (
    <LeaveGuard status={submit.status}>
    <form ref={formRef} noValidate onSubmit={onSubmit} className="space-y-4">
      <Card title="Your application">
        <div className="grid gap-3 md:grid-cols-2">
          <DateField label="Move-in date" name="move_in_date" value={values.moveIn} onChange={(moveIn) => patch({ moveIn })} min={todayIso()} error={errors.move_in_date} required />
          <TextField
            label="Number of children"
            name="children_count"
            value={values.children}
            onChange={(children) => patch({ children })}
            error={errors.children_count}
            hint="We only ask how many. Please don't include any details about them."
            inputMode="numeric"
            maxLength={2}
          />
          <div className="md:col-span-2">
            <CheckboxField label="I have pets" name="has_pets" checked={values.hasPets} onChange={(hasPets) => patch({ hasPets })} />
            {values.hasPets && (
              <TextArea label="About your pets" name="pets_detail" value={values.petsDetail} onChange={(petsDetail) => patch({ petsDetail })} maxLength={500} rows={2} error={errors.pets_detail} required />
            )}
          </div>
          <div className="md:col-span-2">
            <TextArea label="Message to the landlord or agency (optional)" name="message" value={values.message} onChange={(message) => patch({ message })} maxLength={2000} rows={4} error={errors.message} />
          </div>
        </div>
      </Card>

      <Card title="About you">
        <div className="grid gap-3 md:grid-cols-2">
          <TextField label="Your full name" name="lead.full_name" value={values.lead.fullName} onChange={(fullName) => patchLead({ fullName })} error={errors["lead.full_name"]} hint="This is also the name on your account." maxLength={200} autoComplete="name" required />
          <SelectField label="Your employment status" name="lead.employment_status" value={values.lead.employment} onChange={(employment) => patchLead({ employment })} options={EMPLOYMENT_OPTIONS} error={errors["lead.employment_status"]} />
          <TextField label="Your annual income (£, optional)" name="lead.annual_income_pence" value={values.lead.income} onChange={(income) => patchLead({ income })} error={errors["lead.annual_income_pence"]} inputMode="decimal" maxLength={13} />
        </div>
        <p className="mt-2 text-xs text-body">We use your account email, {me?.user.email}, to contact you.</p>
      </Card>

      <Card title="Other people">
        <p className="text-sm text-body">
          Add everyone aged 18 or over who will live in the property. Joint applicants sign the tenancy with you; other adults live there but don't sign. Every adult needs a Right to Rent check.
        </p>
        <p className="mt-1 text-xs text-body">{people} of {MAX_PEOPLE} people, including you.</p>
        {errors.people && <p role="alert" className="mt-1 text-xs font-semibold text-red-700">{errors.people}</p>}
        <div className="mt-3 space-y-3">
          {values.joint.map((j, i) => (
            <fieldset key={j.key} className="space-y-3 rounded-xl border border-line p-3">
              <legend className="px-1 text-sm font-semibold text-navy">Joint applicant {i + 1}</legend>
              <div className="grid gap-3 md:grid-cols-2">
                <TextField label="Full name" name={`joint_applicants.${i}.full_name`} value={j.fullName} onChange={(fullName) => patchJoint(i, { fullName })} error={errors[`joint_applicants.${i}.full_name`]} maxLength={200} autoComplete="off" required />
                <TextField label="Email" name={`joint_applicants.${i}.email`} type="email" inputMode="email" value={j.email} onChange={(email) => patchJoint(i, { email })} error={errors[`joint_applicants.${i}.email`]} autoComplete="off" required />
                <SelectField label="Employment status" name={`joint_applicants.${i}.employment_status`} value={j.employment} onChange={(employment) => patchJoint(i, { employment })} options={EMPLOYMENT_OPTIONS} error={errors[`joint_applicants.${i}.employment_status`]} />
                <TextField label="Annual income (£, optional)" name={`joint_applicants.${i}.annual_income_pence`} value={j.income} onChange={(income) => patchJoint(i, { income })} error={errors[`joint_applicants.${i}.annual_income_pence`]} inputMode="decimal" maxLength={13} />
              </div>
              <Button type="button" variant="ghost" aria-label={`Remove joint applicant ${i + 1}`} onClick={() => patch({ joint: values.joint.filter((_, k) => k !== i) })}>Remove</Button>
            </fieldset>
          ))}
          {values.occupiers.map((o, i) => (
            <fieldset key={o.key} className="space-y-3 rounded-xl border border-line p-3">
              <legend className="px-1 text-sm font-semibold text-navy">Other adult {i + 1}</legend>
              <div className="grid gap-3 md:grid-cols-2">
                <TextField label="Full name" name={`occupiers.${i}.full_name`} value={o.fullName} onChange={(fullName) => patchOccupier(i, { fullName })} error={errors[`occupiers.${i}.full_name`]} maxLength={200} autoComplete="off" required />
                <TextField label="Email (optional)" name={`occupiers.${i}.email`} type="email" inputMode="email" value={o.email} onChange={(email) => patchOccupier(i, { email })} error={errors[`occupiers.${i}.email`]} autoComplete="off" />
              </div>
              <Button type="button" variant="ghost" aria-label={`Remove other adult ${i + 1}`} onClick={() => patch({ occupiers: values.occupiers.filter((_, k) => k !== i) })}>Remove</Button>
            </fieldset>
          ))}
        </div>
        <div className="mt-3 flex flex-col gap-2 md:flex-row">
          <Button type="button" variant="secondary" disabled={full} onClick={() => patch({ joint: [...values.joint, { key: nextKey(), fullName: "", email: "", employment: "", income: "" }] })}>
            Add a joint applicant
          </Button>
          <Button type="button" variant="secondary" disabled={full} onClick={() => patch({ occupiers: [...values.occupiers, { key: nextKey(), fullName: "", email: "" }] })}>
            Add another adult who will live here
          </Button>
        </div>
      </Card>

      <FormError error={submit.error} fallback="Could not send your application. Please try again." />
      <Button type="submit" className="w-full md:w-auto" loading={submit.isPending}>Send application</Button>
    </form>
    </LeaveGuard>
  );
}
