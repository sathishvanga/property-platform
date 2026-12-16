import type { FieldErrors } from "@/api/errors";

export type PreferredRow = { key: string; date: string; part: string };
export type RequestValues = { fullName: string; times: PreferredRow[]; phone: string; message: string };

export const MAX_TIMES = 3;
const PHONE = /^\+?[0-9][0-9 ]*$/;

function addDays(iso: string, days: number): string {
  const [y, m, d] = iso.split("-").map(Number);
  const next = new Date(Date.UTC(y, m - 1, d + days));
  return next.toISOString().slice(0, 10);
}

export function lastPreferredDate(today: string): string {
  return addDays(today, 60);
}

/** The same limits as the API (spec 2026-12-16 viewings, section 7). */
export function validateRequest(v: RequestValues, today: string): FieldErrors {
  const errors: FieldErrors = {};
  if (!v.fullName.trim()) errors.full_name = "Enter your full name";
  const last = lastPreferredDate(today);
  const seen = new Set<string>();
  v.times.forEach((t, i) => {
    if (!t.date) errors[`preferred_times.${i}.date`] = "Choose a date";
    else if (t.date < today || t.date > last) errors[`preferred_times.${i}.date`] = "Choose a date from today to 60 days ahead";
    const key = `${t.date}|${t.part}`;
    if (t.date && seen.has(key)) errors[`preferred_times.${i}.part`] = "Each preferred time must be different";
    seen.add(key);
  });
  const phone = v.phone.trim();
  if (phone && (phone.length < 7 || phone.length > 20 || !PHONE.test(phone))) {
    errors.phone = "Enter a phone number using digits, spaces and an optional + at the start";
  }
  if (v.message.length > 1000) errors.message = "Keep your message to 1,000 characters";
  return errors;
}
