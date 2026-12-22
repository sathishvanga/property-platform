export type Option = { value: string; label: string };

export const toOptions = (labels: Record<string, string>): Option[] =>
  Object.entries(labels).map(([value, text]) => ({ value, label: text }));

export function label(labels: Record<string, string>, key: string | null | undefined): string {
  if (!key) return "-";
  return labels[key] ?? key;
}

export const JURISDICTION_LABELS: Record<string, string> = {
  england: "England",
  wales: "Wales",
  scotland: "Scotland",
  northern_ireland: "Northern Ireland",
};

export const PROPERTY_TYPE_LABELS: Record<string, string> = {
  flat: "Flat",
  house: "House",
  maisonette: "Maisonette",
  bungalow: "Bungalow",
  studio: "Studio",
  room: "Room",
  other: "Other",
};

export const FURNISHING_LABELS: Record<string, string> = {
  furnished: "Furnished",
  part_furnished: "Part furnished",
  unfurnished: "Unfurnished",
};

export const APPROVAL_AUTHORITY_LABELS: Record<string, string> = {
  landlord: "Landlord decides applications",
  agency: "Agency decides applications (delegated by the landlord)",
};

export const RENT_FREQUENCY_LABELS: Record<string, string> = { monthly: "Monthly", weekly: "Weekly" };

export const END_REASON_LABELS: Record<string, string> = {
  notice_given: "Notice given",
  fixed_term_ended: "Fixed term ended",
  surrender: "Surrender",
  eviction: "Eviction",
  created_in_error: "Created in error",
  other: "Other",
  renewed: "Renewed",
};

/** The reasons a person may choose in the end form: `renewed` is set only by a renewal (spec 9, D3). */
export const END_FORM_REASONS: Record<string, string> = Object.fromEntries(
  Object.entries(END_REASON_LABELS).filter(([value]) => value !== "renewed"),
);

export const EMPLOYMENT_STATUS_LABELS: Record<string, string> = {
  employed: "Employed",
  self_employed: "Self-employed",
  student: "Student",
  retired: "Retired",
  unemployed: "Unemployed",
  other: "Other",
};

export const PERSON_KIND_LABELS: Record<string, string> = {
  lead: "Lead applicant",
  joint_applicant: "Joint applicant",
  occupier: "Adult occupier",
};

// Spec 2026-12-16, 7.1: why a listing was reported or taken down.
export const REPORT_REASON_LABELS: Record<string, string> = {
  scam: "Suspected scam",
  discriminatory: "Discriminatory content",
  misleading: "Misleading information",
  already_let: "Already let",
  offensive: "Offensive content",
  other: "Other",
};
