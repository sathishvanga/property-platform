import { Badge, type BadgeTone } from "./Badge";

type Audience = "staff" | "applicant";

const STAFF: Record<string, [string, BadgeTone]> = {
  occupied: ["Occupied", "green"],
  vacant: ["Vacant", "amber"],
  archived: ["Archived", "gray"],
  draft: ["Draft", "gray"],
  active: ["Active", "green"],
  ended: ["Ended", "gray"],
  cancelled: ["Cancelled", "gray"],
  published: ["Published", "green"],
  closed: ["Closed", "gray"],
  submitted: ["Awaiting review", "amber"],
  under_review: ["Under review", "blue"],
  approved: ["Approved", "green"],
  rejected: ["Rejected", "red"],
  withdrawn: ["Withdrawn", "gray"],
  pending: ["Pending", "amber"],
  passed: ["Passed", "green"],
  failed: ["Failed", "red"],
  not_required: ["Not required", "gray"],
  ready: ["Ready", "green"],
  removed: ["Removed", "gray"],
};

// Only the outcomes are worded differently for applicants; waiting states match the landlord's view.
const APPLICANT: Record<string, [string, BadgeTone]> = {
  approved: ["Successful", "green"],
  rejected: ["Unsuccessful", "gray"],
  withdrawn: ["Withdrawn", "gray"],
};

function lookup(status: string, audience: Audience): [string, BadgeTone] {
  const entry = (audience === "applicant" ? APPLICANT[status] : undefined) ?? STAFF[status];
  if (entry) return entry;
  const words = status.replace(/_/g, " ");
  return [words.charAt(0).toUpperCase() + words.slice(1), "gray"];
}

export function statusLabel(status: string, audience: Audience = "staff"): string {
  return lookup(status, audience)[0];
}

export function StatusBadge({ status, audience = "staff" }: { status: string; audience?: Audience }) {
  const [text, tone] = lookup(status, audience);
  return <Badge tone={tone}>{text}</Badge>;
}
