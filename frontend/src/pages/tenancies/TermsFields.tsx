import type { FieldErrors } from "@/api/errors";
import { MAX_RENT_PENCE, poundsToPence } from "@/lib/format";
import { RENT_FREQUENCY_LABELS, toOptions } from "@/lib/labels";
import { DateField, SelectField, TextField } from "@/ui";

export type TermsValues = { start_date: string; end_date: string; rent: string; rent_frequency: string; notice_period_days: string };

export const EMPTY_TERMS: TermsValues = { start_date: "", end_date: "", rent: "", rent_frequency: "monthly", notice_period_days: "30" };

const DAYS = /^\d{1,3}$/;

export function validateNotice(value: string): FieldErrors {
  return DAYS.test(value) && Number(value) <= 365 ? {} : { notice_period_days: "Enter a number of days from 0 to 365" };
}

export function validateTerms(v: TermsValues): FieldErrors {
  const errors: FieldErrors = {};
  if (!v.start_date) errors.start_date = "Choose a start date";
  if (v.end_date && v.start_date && v.end_date <= v.start_date) errors.end_date = "The end date must be after the start date";
  const pence = poundsToPence(v.rent);
  if (pence === null || pence <= 0 || pence > MAX_RENT_PENCE) errors.rent_pence = "Enter the rent in pounds, like 1850";
  return { ...errors, ...validateNotice(v.notice_period_days) };
}

export function TermsFields({ values, onChange, errors }: { values: TermsValues; onChange: (v: TermsValues) => void; errors: FieldErrors }) {
  const set = (key: keyof TermsValues) => (v: string) => onChange({ ...values, [key]: v });
  return (
    <div className="grid gap-3 md:grid-cols-2">
      <DateField label="Start date" name="start_date" value={values.start_date} onChange={set("start_date")} error={errors.start_date} required />
      <DateField
        label="End date (optional)"
        name="end_date"
        value={values.end_date}
        onChange={set("end_date")}
        min={values.start_date || undefined}
        error={errors.end_date}
        hint="Leave blank for a periodic tenancy."
      />
      <TextField label="Rent (£)" name="rent" value={values.rent} onChange={set("rent")} error={errors.rent_pence} inputMode="decimal" maxLength={13} required />
      <SelectField label="Rent is paid" name="rent_frequency" value={values.rent_frequency} onChange={set("rent_frequency")} options={toOptions(RENT_FREQUENCY_LABELS)} error={errors.rent_frequency} />
      <TextField label="Notice period (days)" name="notice_period_days" value={values.notice_period_days} onChange={set("notice_period_days")} error={errors.notice_period_days} inputMode="numeric" maxLength={3} required />
    </div>
  );
}
