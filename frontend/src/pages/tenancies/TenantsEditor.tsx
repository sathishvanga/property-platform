import { useId } from "react";
import type { components } from "@/api/schema";
import type { FieldErrors } from "@/api/errors";
import { useAuth } from "@/auth/AuthProvider";
import { useSelfManaged } from "@/auth/workspace";
import { isEmail } from "@/lib/validation";
import { Button, SelectField, TextField } from "@/ui";
import { useMembers } from "./queries";

type TenancyOut = components["schemas"]["TenancyOut"];
type TenantIn = components["schemas"]["TenantIn"];

export type TenantRow = { key: string; mode: "existing" | "new"; userId: string; fullName: string; email: string; isLead: boolean; label?: string };

let rowCounter = 0;
export function newTenantRow(isLead = false, mode: TenantRow["mode"] = "existing"): TenantRow {
  rowCounter += 1;
  return { key: `row-${rowCounter}`, mode, userId: "", fullName: "", email: "", isLead };
}

/** Choosing an existing person reads GET /members (staff.view). Without it, new rows start as "a new person". */
export function useCanPickExisting(): boolean {
  return useAuth().can("staff.view");
}

export function rowsFromTenancy(t: TenancyOut): TenantRow[] {
  return t.tenants.map((x) =>
    x.user_id
      ? { key: x.id, mode: "existing", userId: x.user_id, fullName: x.full_name, email: x.email ?? "", isLead: x.is_lead, label: x.full_name }
      : { key: x.id, mode: "new", userId: "", fullName: x.full_name, email: x.email ?? "", isLead: x.is_lead },
  );
}

export function toTenantIn(r: TenantRow): TenantIn {
  return r.mode === "existing"
    ? { user_id: r.userId, full_name: null, email: null, is_lead: r.isLead }
    : { user_id: null, full_name: r.fullName.trim(), email: r.email.trim(), is_lead: r.isLead };
}

export function validateTenants(rows: TenantRow[]): FieldErrors {
  const errors: FieldErrors = {};
  if (rows.length === 0) errors.tenants = "Add at least one tenant";
  else if (rows.filter((r) => r.isLead).length !== 1) errors.tenants = "Choose one lead tenant";
  const users = new Set<string>();
  const emails = new Set<string>();
  rows.forEach((r, i) => {
    if (r.mode === "existing") {
      if (!r.userId) errors[`tenants.${i}.user_id`] = "Choose a person";
      else if (users.has(r.userId)) errors[`tenants.${i}.user_id`] = "This person is already a tenant";
      users.add(r.userId);
      return;
    }
    if (!r.fullName.trim()) errors[`tenants.${i}.full_name`] = "Enter the tenant's full name";
    if (!isEmail(r.email)) {
      errors[`tenants.${i}.email`] = "Enter a valid email address, like name@example.com";
      return;
    }
    const key = r.email.trim().toLowerCase();
    if (emails.has(key)) errors[`tenants.${i}.email`] = "This email is already used for another tenant";
    emails.add(key);
  });
  return errors;
}

export function TenantsEditor({ rows, onChange, errors }: { rows: TenantRow[]; onChange: (rows: TenantRow[]) => void; errors: FieldErrors }) {
  const leadName = useId();
  const canPick = useCanPickExisting();
  const existingLabel = useSelfManaged() ? "Someone already on the platform" : "Someone already in the agency";
  const members = useMembers(canPick);
  const people = new Map<string, string>();
  for (const m of members.data ?? []) {
    if ((m.role === "tenant" || m.role === "applicant") && m.status !== "removed" && !people.has(m.user_id)) {
      people.set(m.user_id, `${m.full_name} (${m.email})`);
    }
  }
  const update = (i: number, change: Partial<TenantRow>) => onChange(rows.map((r, j) => (j === i ? { ...r, ...change } : r)));
  const setLead = (i: number) => onChange(rows.map((r, j) => ({ ...r, isLead: j === i })));
  const remove = (i: number) => {
    const next = rows.filter((_, j) => j !== i);
    if (next.length > 0 && !next.some((r) => r.isLead)) next[0] = { ...next[0], isLead: true };
    onChange(next);
  };

  return (
    <fieldset className="space-y-3" aria-describedby={errors.tenants ? `${leadName}-error` : undefined}>
      <legend className="text-sm font-semibold text-navy">Tenants</legend>
      {errors.tenants && <p id={`${leadName}-error`} role="alert" className="text-xs font-semibold text-red-700">{errors.tenants}</p>}
      {rows.map((r, i) => {
        const options = [{ value: "", label: canPick && members.isPending ? "Loading people" : "Choose a person" }, ...[...people].map(([value, text]) => ({ value, label: text }))];
        if (r.userId && !people.has(r.userId)) options.push({ value: r.userId, label: r.label ?? r.fullName });
        return (
          <fieldset key={r.key} className="space-y-3 rounded-xl border border-line p-3">
            <legend className="px-1 text-sm font-semibold text-navy">Tenant {i + 1}</legend>
            <SelectField
              label="Who"
              name={`tenants.${i}.mode`}
              value={r.mode}
              onChange={(mode) => update(i, { mode: mode as TenantRow["mode"], userId: "", label: undefined })}
              options={[
                ...(canPick || r.mode === "existing" ? [{ value: "existing", label: existingLabel }] : []),
                { value: "new", label: "A new person (invited when the tenancy starts)" },
              ]}
            />
            {r.mode === "existing" ? (
              <SelectField label="Person" name={`tenants.${i}.user_id`} value={r.userId} onChange={(userId) => update(i, { userId })} options={options} error={errors[`tenants.${i}.user_id`]} required />
            ) : (
              <div className="grid gap-3 md:grid-cols-2">
                <TextField label="Full name" name={`tenants.${i}.full_name`} value={r.fullName} onChange={(fullName) => update(i, { fullName })} error={errors[`tenants.${i}.full_name`]} maxLength={200} autoComplete="off" required />
                <TextField label="Email" name={`tenants.${i}.email`} type="email" inputMode="email" value={r.email} onChange={(email) => update(i, { email })} error={errors[`tenants.${i}.email`]} autoComplete="off" required />
              </div>
            )}
            <div className="flex items-center justify-between gap-2">
              <label className="flex min-h-11 items-center gap-2 text-sm font-semibold text-navy">
                <input type="radio" name={leadName} aria-label={`Lead tenant: ${r.fullName.trim() || r.label || `Tenant ${i + 1}`}`} checked={r.isLead} onChange={() => setLead(i)} className="h-5 w-5 text-primary" />
                Lead tenant
              </label>
              <Button type="button" variant="ghost" aria-label={`Remove tenant ${i + 1}`} onClick={() => remove(i)}>Remove</Button>
            </div>
          </fieldset>
        );
      })}
      <Button
        type="button"
        variant="secondary"
        className="w-full md:w-auto"
        onClick={() => onChange([...rows, newTenantRow(rows.length === 0, canPick ? "existing" : "new")])}
      >
        Add tenant
      </Button>
    </fieldset>
  );
}
