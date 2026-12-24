import type { Workspace } from "@/api/client";
import type { FieldErrors } from "@/api/errors";
import type { components } from "@/api/schema";
import { isEmail, isUkPostcode } from "@/lib/validation";

export type AgencyBody = Omit<components["schemas"]["AgencyIn"], "accept_terms">;
export type WorkspaceChanges = components["schemas"]["WorkspaceUpdate"];
type RedressScheme = NonNullable<AgencyBody["redress_scheme"]>;
type CmpState = AgencyBody["cmp_state"];
type CmpScheme = NonNullable<AgencyBody["cmp_scheme"]>;
/** The choices are typed as the API types them, so a choice it gains or loses is noticed here. */
export type AgencyValues = {
  name: string;
  public_label: string;
  contact_email: string;
  contact_phone: string;
  office_postcode: string;
  office_address: string;
  redress_scheme: RedressScheme | ""; // "" is "Not recorded"
  redress_number: string;
  cmp_state: CmpState;
  cmp_scheme: CmpScheme | ""; // "" is "Choose a scheme"
  cmp_number: string;
  fees_url: string;
};

/** The one name on listings that needs no look by an operator (spec D9), compared as the API
 * compares it. One test for the settings form and the operator console. */
export const isDefaultLabel = (label: string) => label.trim().toLowerCase() === "private landlord";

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

export const REDRESS_OPTIONS: { value: RedressScheme | ""; label: string }[] = [
  { value: "", label: "Not recorded" },
  { value: "tpo", label: "The Property Ombudsman" },
  { value: "property_redress", label: "Property Redress" },
  { value: "other", label: "Another scheme" },
];
export const CMP_STATE_OPTIONS: { value: CmpState; label: string }[] = [
  { value: "not_recorded", label: "Not recorded" },
  { value: "member", label: "We are a member of a scheme" },
  { value: "no_client_money", label: "We do not hold client money" },
];
export const CMP_SCHEME_OPTIONS: { value: CmpScheme | ""; label: string }[] = [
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
  if (v.fees_url.trim() && !/^https:\/\/\S+$/i.test(v.fees_url.trim())) errors.fees_url = "Enter a link that starts with https://";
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
    redress_scheme: v.redress_scheme || null,
    redress_number: v.redress_scheme ? orNull(v.redress_number) : null,
    cmp_state: v.cmp_state,
    cmp_scheme: member ? v.cmp_scheme || null : null,
    cmp_number: member ? orNull(v.cmp_number) : null,
    fees_url: orNull(v.fees_url),
  };
}

/** The API answers these three as plain text: this reads one as a choice of the form, or as
 * undefined when it is a choice this form does not know (which is then left as it is saved). */
const choice = <T extends string>(options: { value: T }[], value: string | null | undefined): T | undefined =>
  options.find((o) => o.value === value)?.value;

/** The form's values for a workspace as the API gives it (Agency settings, spec 9.6). */
export function valuesFromWorkspace(w: Workspace): AgencyValues {
  const d = w.details;
  return {
    name: w.name,
    public_label: w.public_label,
    contact_email: d?.contact_email ?? "",
    contact_phone: d?.contact_phone ?? "",
    office_postcode: d?.office_postcode ?? "",
    office_address: d?.office_address ?? "",
    redress_scheme: choice(REDRESS_OPTIONS, d?.redress_scheme) ?? "",
    redress_number: d?.redress_number ?? "",
    cmp_state: choice(CMP_STATE_OPTIONS, d?.cmp_state) ?? "not_recorded",
    cmp_scheme: choice(CMP_SCHEME_OPTIONS, d?.cmp_scheme) ?? "",
    cmp_number: d?.cmp_number ?? "",
    fees_url: d?.fees_url ?? "",
  };
}

/** The two names of a self-managed workspace, in the words of the form that created it. */
export function validateNames(v: Pick<AgencyValues, "name" | "public_label">): FieldErrors {
  const errors: FieldErrors = {};
  if (!v.name.trim()) errors.name = "Enter a workspace name";
  else if (!between(v.name, 2, 120)) errors.name = "Enter between 2 and 120 characters";
  if (!v.public_label.trim()) errors.public_label = "Enter the name shown on listings";
  else if (!between(v.public_label, 2, 80)) errors.public_label = "Enter between 2 and 80 characters";
  return errors;
}

const NAMES = ["name", "public_label"] as const;
const AGENCY_FIELDS = [
  ...NAMES, "contact_email", "contact_phone", "office_postcode", "office_address",
  "redress_scheme", "redress_number", "cmp_state", "cmp_scheme", "cmp_number", "fees_url",
] as const satisfies readonly (keyof WorkspaceChanges)[];

/** What `PATCH /workspaces/current` is sent: only the fields that differ from the workspace as
 * saved, so the record of the change names what really changed (spec 7.7). An emptied text
 * field goes as "" (the API refuses null there); a scheme that is no longer chosen goes as
 * null, a client money scheme always travels with its state, and a number goes with its scheme
 * (a hidden field never sends what was typed before it was hidden). A self-managed workspace
 * has the two names only. Nothing changed gives an empty object. */
export function workspaceChanges(v: AgencyValues, saved: Workspace): WorkspaceChanges {
  const member = v.cmp_state === "member";
  const d = saved.details;
  const was = valuesFromWorkspace(saved);
  // A saved scheme this form does not know shows as "Not recorded" and is left as it is saved,
  // with its number, until the person chooses one.
  const keepsRedress = Boolean(d?.redress_scheme) && !was.redress_scheme && !v.redress_scheme;
  // Typed as the request is, so a field of the wrong kind cannot be sent.
  const next: Required<WorkspaceChanges> = {
    name: v.name.trim(),
    public_label: v.public_label.trim(),
    contact_email: v.contact_email.trim(),
    contact_phone: v.contact_phone.trim(),
    office_postcode: v.office_postcode.trim(),
    office_address: v.office_address.trim(),
    redress_scheme: v.redress_scheme || null,
    redress_number: v.redress_scheme ? v.redress_number.trim() : keepsRedress ? (d?.redress_number ?? "") : "",
    cmp_state: v.cmp_state,
    cmp_scheme: member ? v.cmp_scheme || null : null,
    cmp_number: member ? v.cmp_number.trim() : "",
    fees_url: v.fees_url.trim(),
  };
  const before: Required<WorkspaceChanges> = {
    name: saved.name,
    public_label: saved.public_label,
    contact_email: d?.contact_email ?? "",
    contact_phone: d?.contact_phone ?? "",
    office_postcode: d?.office_postcode ?? "",
    office_address: d?.office_address ?? "",
    redress_scheme: was.redress_scheme || null,
    redress_number: d?.redress_number ?? "",
    cmp_state: was.cmp_state,
    cmp_scheme: was.cmp_scheme || null,
    cmp_number: d?.cmp_number ?? "",
    fees_url: d?.fees_url ?? "",
  };
  const keys: readonly (keyof WorkspaceChanges)[] = saved.kind === "agency" ? AGENCY_FIELDS : NAMES;
  const changed: WorkspaceChanges = {};
  const copy = <K extends keyof WorkspaceChanges>(key: K) => {
    if (next[key] !== before[key]) changed[key] = next[key];
  };
  keys.forEach(copy);
  if ("cmp_scheme" in changed) changed.cmp_state = next.cmp_state;
  return changed;
}
