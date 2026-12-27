import type { components } from "@/api/schema";
import { formatDate, formatDateTime } from "@/lib/format";
import type { Step } from "@/ui";

type ApplicationOut = components["schemas"]["ApplicationOut"];
const OPEN = new Set(["submitted", "under_review"]);

function viewingStep(a: ApplicationOut): Step {
  const v = a.viewing;
  if (!v) return { title: "Viewing", note: "None asked for", state: "done" };
  if (v.status === "requested") return { title: "Viewing", note: "Waiting for a time", state: "now" };
  if (v.status === "scheduled") return { title: "Viewing", note: v.starts_at ? formatDateTime(v.starts_at) : "Booked", state: "now" };
  return { title: "Viewing", note: v.status === "attended" ? "Attended" : "Missed", state: "done" };
}

/** Where an application is, for the people who handle it. */
export function staffSteps(a: ApplicationOut): Step[] {
  const open = OPEN.has(a.status);
  const missing = a.missing_checks;
  const outcome = a.status === "approved" ? "Approved" : a.status === "rejected" ? "Rejected" : "Withdrawn";
  return [
    { title: "Applied", note: formatDate(a.created_at), state: "done" },
    { ...viewingStep(a), ...(open ? {} : { state: "done" as const }) },
    { title: "Checks", note: !open ? undefined : missing.length > 0 ? `Needed: ${missing.join(", ")}` : "All required checks done", state: open && missing.length > 0 ? "now" : "done" },
    { title: "Decision", note: open ? (a.can_decide ? "Yours to make" : "Waiting for the decision") : outcome, state: !open ? "done" : missing.length > 0 ? "later" : "now" },
    ...(open || a.status === "approved" ? [{ title: "Tenancy", note: a.tenancy_id ? "Created" : undefined, state: a.tenancy_id ? ("done" as const) : ("later" as const) }] : []),
  ];
}

/** The same for the person who applied: what happened, who has it now and what comes next. Never
 * the checks or a reason. */
export function applicantSteps(a: ApplicationOut, agency: string): Step[] {
  const open = OPEN.has(a.status);
  const viewing = viewingStep(a);
  if (a.status === "withdrawn") {
    return [{ title: "Sent", note: formatDate(a.created_at), state: "done" }, { title: "Withdrawn", note: "You withdrew this application", state: "done" }];
  }
  return [
    { title: "Sent", note: formatDate(a.created_at), state: "done" },
    { ...viewing, ...(open ? {} : { state: "done" as const }) },
    { title: "Being reviewed", note: open ? `${agency} is looking at it` : undefined, state: open ? "now" : "done" },
    {
      title: "Decision",
      note: open ? "We will email you" : a.status === "approved" ? "Successful. Your agreement comes next." : "Unsuccessful this time",
      state: open ? "later" : "done",
    },
  ];
}
