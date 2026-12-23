import type { FieldErrors } from "@/api/errors";
import { Card, SelectField, TextField } from "@/ui";
import { CMP_SCHEME_OPTIONS, CMP_STATE_OPTIONS, REDRESS_OPTIONS, type AgencyValues } from "./agencyForm";

export const STATED_INTRO =
  "You can add these now or later. They are shown on your adverts as stated by you. Agencies that leave them empty usually wait longer for review.";

/** The fields that are typed, not chosen from a list. */
type TextKey = Exclude<keyof AgencyValues, "redress_scheme" | "cmp_state" | "cmp_scheme">;
type TextOptions = { hint?: string; required?: boolean; maxLength?: number; type?: string; autoComplete?: string; inputMode?: "text" | "email" };

/** The agency's fields, shared by Start an agency and Agency settings (spec 9.2, 9.6): one
 * column, the details an agency may leave for later in their own card under a heading.
 * `intro` is the line above those details (sign-up's by default, null for none); `note` is a
 * line under them (settings says there how they are shown). */
export function AgencyFields({
  values, errors, onChange, title, intro = STATED_INTRO, note,
}: {
  values: AgencyValues;
  errors: FieldErrors;
  onChange: <K extends keyof AgencyValues>(key: K, value: AgencyValues[K]) => void;
  title?: string;
  intro?: string | null;
  note?: string;
}) {
  const text = (key: TextKey, label: string, options: TextOptions = {}) => (
    <TextField label={label} name={key} value={values[key]} onChange={(v) => onChange(key, v)} error={errors[key]} {...options} />
  );
  return (
    <>
      <Card title={title}>
        <div className="space-y-3">
          {text("name", "Agency name", { hint: "The name your team, landlords and tenants will see.", required: true, maxLength: 120, autoComplete: "organization" })}
          {text("public_label", "Name shown on listings", {
            hint: "The name the public sees on your adverts. We look at it before your first listing goes live.",
            required: true,
            maxLength: 80,
          })}
          {text("contact_email", "Contact email", { required: true, type: "email", inputMode: "email", autoComplete: "email", maxLength: 320 })}
          {text("contact_phone", "Contact phone", { required: true, type: "tel", autoComplete: "tel", maxLength: 30 })}
          {text("office_postcode", "Office postcode", { required: true, autoComplete: "postal-code", maxLength: 10 })}
          {text("office_address", "Office address (optional)", { maxLength: 200, autoComplete: "street-address" })}
        </div>
      </Card>
      <Card title="Details shown on your listings">
        <div className="space-y-3">
          {intro && <p className="text-sm text-body">{intro}</p>}
          <SelectField label="Redress scheme" name="redress_scheme" value={values.redress_scheme} onChange={(v) => onChange("redress_scheme", v)} options={REDRESS_OPTIONS} error={errors.redress_scheme} />
          {values.redress_scheme && text("redress_number", "Membership number", { maxLength: 40 })}
          <SelectField label="Client money protection" name="cmp_state" value={values.cmp_state} onChange={(v) => onChange("cmp_state", v)} options={CMP_STATE_OPTIONS} error={errors.cmp_state} />
          {values.cmp_state === "member" && (
            <>
              <SelectField label="Scheme" name="cmp_scheme" value={values.cmp_scheme} onChange={(v) => onChange("cmp_scheme", v)} options={CMP_SCHEME_OPTIONS} error={errors.cmp_scheme} required />
              {text("cmp_number", "Client money scheme membership number", { maxLength: 40 })}
            </>
          )}
          {text("fees_url", "Link to your fees", { hint: "The page on your website that lists your fees.", type: "url", maxLength: 300 })}
          {note && <p className="border-t border-surface pt-3 text-sm text-body">{note}</p>}
        </div>
      </Card>
    </>
  );
}
