import type { BadgeTone } from "@/ui";
import { formatDate } from "@/lib/format";

/** Limits shared with the API (spec 8b, sections 5 and 7.8). */
export const MAX_MESSAGE = 2000;
export const MAX_NOTE = 1000;
export const MAX_LABEL = 80;
export const MAX_COMMENT = 2000;

export const STATUSES: Record<string, [string, BadgeTone]> = {
  requested: ["Requested", "amber"],
  scheduled: ["Scheduled", "blue"],
  completed: ["Completed", "green"],
  cancelled: ["Cancelled", "gray"],
  missed: ["Did not go ahead", "red"],
};

export const PURPOSES: Record<string, string> = {
  routine: "Routine inspection",
  check_in: "Check-in",
  check_out: "Check-out",
  other: "Other",
};

export const REPLIES: Record<string, string> = {
  suits: "This time suits me",
  another_time: "Asked for another time",
  none: "No reply yet",
};

export const SEVERITIES: Record<string, [string, BadgeTone]> = {
  info: ["For information", "gray"],
  minor: ["Minor", "blue"],
  attention: ["Needs attention", "amber"],
  urgent: ["Urgent", "red"],
};

export const CONDITIONS: Record<string, [string, BadgeTone]> = {
  good: ["Good", "green"],
  fair: ["Fair", "amber"],
  poor: ["Poor", "red"],
  not_inspected: ["Not inspected", "gray"],
};

export const TENANT_PRESENT: Record<string, string> = { yes: "Yes", no: "No", not_recorded: "Not recorded" };

/** "Routine inspection", or the label given for "Other". */
export function purposeText(purpose: string, label: string): string {
  return purpose === "other" ? label || "Other" : PURPOSES[purpose] ?? purpose;
}

/** "10:30" from the API's "10:30:00". */
export function hhmm(time: string | null | undefined): string {
  return time ? time.slice(0, 5) : "";
}

/** "14 Jan 2027, 10:00 to 12:00", "14 Jan 2027", or "Not scheduled yet". */
export function visitText(v: { planned_on: string | null; time_from: string | null; time_to: string | null }): string {
  if (!v.planned_on) return "Not scheduled yet";
  const day = formatDate(v.planned_on);
  return v.time_from && v.time_to ? `${day}, ${hhmm(v.time_from)} to ${hhmm(v.time_to)}` : day;
}

/** "{Agent}": "your agent" in an agency workspace, "the owner" in a self-managed one. */
/** Spec D13: an acknowledgement is not agreement, and the screen says so. */
export const ACKNOWLEDGE_MEANING = "Acknowledging means you have read the report. It does not mean you agree with it.";

export function agentWord(selfManaged: boolean, start = false): string {
  const word = selfManaged ? "the owner" : "your agent";
  return start ? word[0].toUpperCase() + word.slice(1) : word;
}

export function statusLabel(status: string): string {
  return STATUSES[status]?.[0] ?? status;
}
