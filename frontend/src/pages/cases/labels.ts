import type { BadgeTone } from "@/ui";

/** Limits shared with the API (spec 8a, sections 5 and 8). */
export const MAX_TITLE = 120;
export const MAX_TEXT = 5000;
export const MAX_FILES = 5;
export const MAX_FILE_BYTES = 10 * 1024 * 1024;
export const ACCEPT = "image/jpeg,image/png,image/webp,application/pdf";
const ACCEPTED_TYPES = ACCEPT.split(",");

export const ISSUE_STATUSES: Record<string, [string, BadgeTone]> = {
  submitted: ["Submitted", "amber"],
  under_review: ["Under review", "blue"],
  action_being_arranged: ["Action being arranged", "blue"],
  in_progress: ["In progress", "blue"],
  awaiting_completion: ["Awaiting completion", "purple"],
  resolved: ["Resolved", "green"],
  reopened: ["Reopened", "red"],
};

export const PRIORITIES: Record<string, string> = { low: "Low", normal: "Normal", high: "High", urgent: "Urgent" };

export const ISSUE_CATEGORIES: Record<string, string> = {
  plumbing: "Plumbing and water",
  heating: "Heating and hot water",
  electrical: "Electrical",
  gas: "Gas",
  appliances: "Appliances",
  damp_mould: "Damp and mould",
  doors_windows_locks: "Doors, windows and locks",
  roof_structure: "Roof and structure",
  pests: "Pests",
  outside: "Outside areas",
  other: "Other",
};

export const COMPLAINT_STATUSES: Record<string, [string, BadgeTone]> = {
  submitted: ["Submitted", "amber"],
  acknowledged: ["Acknowledged", "blue"],
  under_investigation: ["Under investigation", "blue"],
  escalated: ["Escalated", "red"],
  closed: ["Closed", "gray"],
};

export const OUTCOMES: Record<string, string> = {
  upheld: "Upheld",
  partly_upheld: "Partly upheld",
  not_upheld: "Not upheld",
  withdrawn: "Withdrawn",
};

/** "Service from the agency", or "from the owner" in a self-managed workspace. */
export function complaintCategories(selfManaged: boolean): Record<string, string> {
  return {
    service: selfManaged ? "Service from the owner" : "Service from the agency",
    repairs_handling: "Handling of repairs",
    communication: "Communication",
    staff_conduct: "Staff conduct",
    fees_charges: "Fees and charges",
    deposit: "Deposit",
    other: "Other",
  };
}

export function options(labels: Record<string, string>): { value: string; label: string }[] {
  return Object.entries(labels).map(([value, label]) => ({ value, label }));
}

export function issueStatusLabel(status: string): string {
  return ISSUE_STATUSES[status]?.[0] ?? status;
}

export function complaintStatusLabel(status: string): string {
  return COMPLAINT_STATUSES[status]?.[0] ?? status;
}

/** Client-side checks before an upload; the server checks again from the bytes. */
export function fileProblem(file: File): string | null {
  if (!ACCEPTED_TYPES.includes(file.type)) return `${file.name}: Attach a photo (JPEG, PNG or WebP) or a PDF`;
  if (file.size > MAX_FILE_BYTES) return `${file.name}: Each file must be 10 MB or smaller`;
  return null;
}

export function textProblem(value: string, max: number, message: string): string | undefined {
  const length = value.trim().length;
  return length === 0 || length > max ? message : undefined;
}
