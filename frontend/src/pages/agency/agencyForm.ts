import type { FieldErrors } from "@/api/errors";
import type { components } from "@/api/schema";
import { isEmail, isUkPostcode } from "@/lib/validation";

export type AgencyBody = Omit<components["schemas"]["AgencyIn"], "accept_terms">;
export type AgencyValues = {
  name: string;
  public_label: string;
  contact_email: string;
  contact_phone: string;
  office_postcode: string;
  office_address: string;
  redress_scheme: string; // "" is "Not recorded"
  redress_number: string;
  cmp_state: string;
  cmp_scheme: string;
  cmp_number: string;
  fees_url: string;
};

export const EMPTY_AGENCY: AgencyValues = {
  name: "",
  public_label: "",
  contact_email: "",
  contact_phone: "",
  office_postcode: "",
  office_address: "",
  redress_scheme: "",
  redress_number: "",
  cmp_state: "not_recorded",
  cmp_scheme: "",
  cmp_number: "",
  fees_url: "",
};

export const REDRESS_OPTIONS = [
  { value: "", label: "Not recorded" },
  { value: "tpo", label: "The Property Ombudsman" },
  { value: "property_redress", label: "Property Redress" },
  { value: "other", label: "Another scheme" },
];
export const CMP_STATE_OPTIONS = [
  { value: "not_recorded", label: "Not recorded" },
  { value: "member", label: "We are a member of a scheme" },
  { value: "no_client_money", label: "We do not hold client money" },
];
export const CMP_SCHEME_OPTIONS = [
  { value: "", label: "Choose a scheme" },
  { value: "client_money_protect", label: "Client Money Protect" },
  { value: "money_shield", label: "Money Shield" },
  { value: "propertymark", label: "Propertymark" },
  { value: "rics", label: "RICS" },
  { value: "safeagent", label: "Safeagent" },
  { value: "ukala", label: "UKALA" },
  { value: "other", label: "Another scheme" },
];
/** The words for a stored value; "Not recorded" for none (settings, operator and public pages). */
export const optionLabel = (options: { value: string; label: string }[], value: string | null | undefined) =>
  options.find((o) => o.value === (value ?? ""))?.label ?? "Not recorded";

const between = (value: string, min: number, max: number) => value.trim().length >= min && value.trim().length <= max;
// The API's own rule: digits, spaces and + ( ) - only, 7 to 30 characters, 7 to 20 of them digits.
const PHONE = /^[0-9+() -]{7,30}$/;
const isPhone = (value: string) => {
  const digits = value.replace(/\D/g, "").length;
  return PHONE.test(value) && digits >= 7 && digits <= 20;
};

/** What can be checked before sending, in the API's own words (spec 8.4), so the person hears
 * about a slip at once. The API checks everything again and its answer is shown per field: the
 * characters of a name, the platform's name, and the finer rules of the fees link are its alone.
 * `terms: null` is a form with no terms box (Agency settings). */
export function validateAgency(v: AgencyValues, { terms }: { terms: boolean | null }): FieldErrors {
  const errors: FieldErrors = {};
  if (!v.name.trim()) errors.name = "Enter the agency's name";
  else if (!between(v.name, 2, 120)) errors.name = "Enter between 2 and 120 characters";
  if (!v.public_label.trim()) errors.public_label = "Enter the name shown on listings";
  else if (!between(v.public_label, 2, 80)) errors.public_label = "Enter between 2 and 80 characters";
  if (!v.contact_email.trim()) errors.contact_email = "Enter a contact email";
  else if (!isEmail(v.contact_email)) errors.contact_email = "Enter an email address";
  if (!v.contact_phone.trim()) errors.contact_phone = "Enter a contact phone number";
  else if (!isPhone(v.contact_phone.trim())) errors.contact_phone = "Enter a phone number of 7 to 20 digits";
  if (!v.office_postcode.trim()) errors.office_postcode = "Enter your office postcode";
  else if (!isUkPostcode(v.office_postcode)) errors.office_postcode = "Enter a full UK postcode";
  if (v.cmp_state === "member" && !v.cmp_scheme) errors.cmp_scheme = "Choose a scheme";
  if (v.fees_url.trim() && !/^https:\/\/\S+$/.test(v.fees_url.trim())) errors.fees_url = "Enter a link that starts with https://";
  if (terms === false) errors.accept_terms = "You must agree to the terms to continue";
  return errors;
}

const orNull = (value: string) => value.trim() || null;

/** Empty optional fields go as null; a scheme and its number only with "member", a membership
 * number only with a redress scheme (a hidden field never sends what was typed before it was hidden). */
export function agencyBody(v: AgencyValues): AgencyBody {
  const member = v.cmp_state === "member";
  return {
    name: v.name.trim(),
    public_label: v.public_label.trim(),
    contact_email: v.contact_email.trim(),
    contact_phone: v.contact_phone.trim(),
    office_postcode: v.office_postcode.trim(),
    office_address: orNull(v.office_address),
    redress_scheme: orNull(v.redress_scheme),
    redress_number: v.redress_scheme ? orNull(v.redress_number) : null,
    cmp_state: v.cmp_state,
    cmp_scheme: member ? orNull(v.cmp_scheme) : null,
    cmp_number: member ? orNull(v.cmp_number) : null,
    fees_url: orNull(v.fees_url),
  } as AgencyBody;
}
