import { formatDate } from "@/lib/format";

/** Spec 9, D8: what is happening at the end of the term, read from the records. Never a judgement. */
export function renewalStateText(t: { renewal_state: string; ended_on?: string | null }): string {
  switch (t.renewal_state) {
    case "in_progress":
      return "Renewal in progress";
    case "ending":
      return t.ended_on ? `Ending on ${formatDate(t.ended_on)}` : "Ending";
    case "renewed":
      return "Renewed";
    case "continuing":
      return "Continuing after the fixed term";
    case "not_fixed_term":
      return "Periodic tenancy: no fixed end date";
    case "ended":
      return "This tenancy has ended";
    default:
      return "No decision recorded";
  }
}

export const GIVEN_BY_LABELS: Record<string, string> = {
  tenant: "The tenant",
  landlord: "The landlord",
  agency: "The agency",
};

/** A self-managed workspace has no agency to give notice (spec D9). */
export function givenByOptions(selfManaged: boolean) {
  return [
    { value: "", label: "Choose who gave notice" },
    ...Object.entries(GIVEN_BY_LABELS)
      .filter(([value]) => !(selfManaged && value === "agency"))
      .map(([value, label]) => ({ value, label })),
  ];
}

export const DEPOSIT_RESPONSE_LABELS: Record<string, string> = {
  not_recorded: "Not recorded",
  agreed: "Agreed",
  disputed: "Disputed",
};

export const DEDUCTION_CATEGORY_LABELS: Record<string, string> = {
  cleaning: "Cleaning",
  damage: "Damage",
  rent: "Rent",
  missing_items: "Missing items",
  other: "Other",
};

export const NOT_RECORDED = "Not recorded";
/** Spec 9, section 6: the archived banner. */
export function readOnlyText(archivedAt: string): string {
  return `Archived on ${formatDate(archivedAt)}. This tenancy is read-only.`;
}
/** Spec 9, section 6: the deposit return card. */
export const NO_MONEY_MOVES = "This is a record. The app does not hold, pay or return deposit money.";
export const NOTICE_NOT_CHECKED = "The app does not check whether a notice meets any requirement.";
export const MAX_NOTE = 500;
export const MAX_KEYS_NOTE = 200;
export const MAX_METER_READINGS = 500;
export const MAX_ADDRESS = 500;
export const MAX_DESCRIPTION = 200;
